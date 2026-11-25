"""Broker fora no instante em que o envio de versões é enfileirado (on_commit, depois do commit).

TransactionTestCase de propósito: só com commit real o callback roda dentro do `update_or_create`, como em
produção. Num TestCase ele só rodaria ao fim do bloco e o teste não provaria nada.
"""
import json
from unittest.mock import patch

from django.test import TransactionTestCase, override_settings
from django.urls import reverse

from registry.models import Cliente, Plano, VersaoAgente
from registry.release_api import EnvioNaoEnfileirado, upsert_versao_agente

from .test_github_releases import _fake_release, _get_releases

TOKEN = "token-ci-teste"


def _broker_fora(*args, **kwargs):
    raise ConnectionError("broker fora")


class EnvioNaoEnfileiradoTests(TransactionTestCase):
    def setUp(self):
        plano = Plano.objects.create(slug="p-env", nome="Plano Env", preco_mensal="0.00")
        with patch("registry.tasks.task_sincronizar_versoes_agente.delay"), \
                patch("registry.tasks.task_sincronizar_plano_cliente.delay"), \
                patch("registry.tasks.task_provisionar_cliente.delay"):
            Cliente.objects.create(
                slug="env-auto", nome="env-auto", cnpj="00.000.000/0099-00", email_contato="e@example.invalid",
                subdominio="env-auto.ararasuite.com.br", plano=plano, status="ativo",
                integracao_secret="s", atualizacao_automatica_agente=True,
            )

    def test_versao_nova_fica_gravada_e_avisa(self):
        with patch("registry.tasks.task_sincronizar_versoes_agente.delay", side_effect=_broker_fora):
            with self.assertRaises(EnvioNaoEnfileirado):
                upsert_versao_agente("5.0.0", "https://example.invalid/a.zip", "A" * 64)

        # Nao desfaz: apagar poderia levar uma versao gravada por outro processo no mesmo instante.
        self.assertTrue(VersaoAgente.objects.filter(versao="5.0.0", ativo=True).exists())

    def test_versao_existente_fica_gravada_e_avisa(self):
        with patch("registry.tasks.task_sincronizar_versoes_agente.delay"):
            upsert_versao_agente("5.1.0", "https://example.invalid/a.zip", "A" * 64)

        with patch("registry.tasks.task_sincronizar_versoes_agente.delay", side_effect=_broker_fora):
            with self.assertRaises(EnvioNaoEnfileirado):
                upsert_versao_agente("5.1.0", "https://example.invalid/b.zip", "B" * 64)

        self.assertEqual(VersaoAgente.objects.get(versao="5.1.0").sha256, "B" * 64)

    def test_erro_com_a_versao_ja_igual_nao_e_reportado_como_envio_falho(self):
        with patch("registry.tasks.task_sincronizar_versoes_agente.delay"):
            upsert_versao_agente("5.5.0", "https://example.invalid/a.zip", "A" * 64)

        with patch("registry.release_api.VersaoAgente.objects.update_or_create", side_effect=RuntimeError("db")):
            with self.assertRaises(RuntimeError):
                upsert_versao_agente("5.5.0", "https://example.invalid/a.zip", "A" * 64)

    def test_rodada_agendada_reporta_envio_falhou_na_versao_nova(self):
        from registry.github_releases import sync_versoes_from_github
        with patch("registry.github_releases.requests.get", side_effect=_get_releases([_fake_release("v5.2.0")])), \
                patch("registry.tasks.task_sincronizar_versoes_agente.delay", side_effect=_broker_fora):
            resultado = sync_versoes_from_github(so_novas=True)

        self.assertEqual(resultado["criadas"], ["5.2.0"])
        self.assertEqual([v for v, _ in resultado["envio_falhou"]], ["5.2.0"])

    def test_botao_alterando_versao_existente_reporta_envio_falhou(self):
        from registry.github_releases import sync_versoes_from_github
        with patch("registry.tasks.task_sincronizar_versoes_agente.delay"):
            upsert_versao_agente("5.3.0", "https://example.invalid/antiga.zip", "A" * 64)

        with patch("registry.github_releases.requests.get", side_effect=_get_releases([_fake_release("v5.3.0")])), \
                patch("registry.tasks.task_sincronizar_versoes_agente.delay", side_effect=_broker_fora):
            resultado = sync_versoes_from_github()

        self.assertEqual(resultado["atualizadas"], ["5.3.0"])
        self.assertEqual([v for v, _ in resultado["envio_falhou"]], ["5.3.0"])

    @override_settings(PDV_LOCAL_RELEASE_TOKEN=TOKEN)
    def test_endpoint_do_ci_responde_503_com_a_versao_gravada(self):
        with patch("registry.tasks.task_sincronizar_versoes_agente.delay", side_effect=_broker_fora):
            response = self.client.post(
                reverse("register_pdv_local_release"),
                data=json.dumps({"versao": "5.4.0", "download_url": "https://example.invalid/c.zip",
                                 "sha256": "C" * 64}),
                content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {TOKEN}",
            )

        self.assertEqual(response.status_code, 503)
        self.assertEqual((response.json()["error"], response.json()["saved"]), ("push_not_enqueued", True))
        self.assertTrue(VersaoAgente.objects.filter(versao="5.4.0").exists())
