"""Botão "⇪ Atualizar" do SyncAgent/PDV na aba Versões do Cliente
(registry.cp_atualizacao_agente + views do ClienteAdmin)."""

from unittest.mock import patch

import requests
from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from registry import cp_atualizacao_agente as atz
from registry.cp_pull import ColetorVersoes
from registry.models import (
    Cliente, InstalacaoAgente, Plano, SincronizacaoVersoesAgente, VersaoAgente,
)


class _FakeResp:
    def __init__(self, status_code, json_data=None, text=""):
        self.status_code = status_code
        self.ok = status_code < 400
        self.text = text or (str(json_data) if json_data is not None else "")
        self._json = json_data

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


def _v(versao, **extra):
    return VersaoAgente.objects.create(
        versao=versao, download_url=f"https://example.com/{versao}.zip", sha256="a" * 64, **extra)


class _Base(TestCase):
    def setUp(self):
        self.plano = Plano.objects.create(slug="p", nome="Plano", preco_mensal="0.00")
        # Signals de curadoria disparam push em on_commit; nos testes (TestCase) o
        # on_commit não roda, mas por garantia não deixa chegar no broker.
        self.cliente = Cliente.objects.create(
            slug="loja", nome="Loja", cnpj="00.000.000/0001-00",
            email_contato="loja@example.invalid", subdominio="loja.ararasuite.com.br",
            plano=self.plano, status="ativo", integracao_secret="segredo-abc",
            versao_erp="0.0.100", versao_erp_detectada="0.0.100",
            atualizacao_automatica_agente=True,
        )
        self.v16 = _v("1.6.0")
        self.v17 = _v("1.7.0")
        self.v19 = _v("1.9.0", erp_minimo="0.0.200")  # exige ERP mais novo
        self.inst = InstalacaoAgente.objects.create(
            cliente=self.cliente, instance_id="agent-01", installation_label="Centro",
            agent_version="1.6.0", active=True)

    def _marcar_sincronizado(self):
        """Simula que o pacote atual já foi publicado no ERP (ha_novidade() = False)."""
        from registry.cp_push import SincronizadorVersoes
        SincronizacaoVersoesAgente.objects.create(
            cliente=self.cliente, status="concluida",
            versoes_enviadas=SincronizadorVersoes(self.cliente)._montar_payload()["packages"])


class VersoesDisponiveisTests(_Base):
    def test_mais_nova_primeiro_sem_as_incompativeis(self):
        self.assertEqual([v.versao for v in atz.versoes_disponiveis(self.cliente)], ["1.7.0", "1.6.0"])

    def test_curadoria_manual(self):
        self.cliente.atualizacao_automatica_agente = False
        self.cliente.save()
        self.cliente.versoes_permitidas.set([self.v16])
        self.assertEqual([v.versao for v in atz.versoes_disponiveis(self.cliente)], ["1.6.0"])

    def test_ignora_aposentada_e_fora_do_padrao(self):
        self.v17.ativo = False
        self.v17.save()
        _v("2.0.0-beta")
        self.assertEqual([v.versao for v in atz.versoes_disponiveis(self.cliente)], ["1.6.0"])


class SolicitarTests(_Base):
    def test_payload_uma_instalacao(self):
        self._marcar_sincronizado()
        resp = _FakeResp(200, {"requested": 1, "skipped": []})
        with patch("requests.post", return_value=resp) as mock_post:
            pedidas, ignoradas = atz.solicitar(self.cliente, "1.7.0", "auto", instance_ids=["agent-01"])

        self.assertEqual((pedidas, ignoradas), (1, []))
        self.assertEqual(mock_post.call_count, 1)  # sem push prévio
        args, kwargs = mock_post.call_args
        self.assertEqual(args[0], "https://loja.ararasuite.com.br/v1/cp/agent-update:request")
        self.assertEqual(kwargs["json"], {
            "cliente_id": str(self.cliente.id), "version": "1.7.0",
            "confirmation_mode": "auto", "instance_ids": ["agent-01"],
        })
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer segredo-abc")
        self.assertTrue(kwargs["headers"]["User-Agent"].startswith("AraraSuite-CP/"))

    def test_todas_e_ignoradas_em_portugues(self):
        self._marcar_sincronizado()
        resp = _FakeResp(200, {"requested": 0, "skipped": [
            {"instance_id": "agent-01", "reason": "downgrade_or_same"}]})
        with patch("requests.post", return_value=resp) as mock_post:
            pedidas, ignoradas = atz.solicitar(self.cliente, "1.6.0")
        self.assertIsNone(mock_post.call_args.kwargs["json"]["instance_ids"])
        self.assertEqual(mock_post.call_args.kwargs["json"]["confirmation_mode"], "confirm")
        self.assertEqual(pedidas, 0)
        self.assertEqual(ignoradas, [("Centro", "já está nessa versão ou acima")])

    def test_publica_versoes_antes_quando_ha_novidade(self):
        respostas = [_FakeResp(200, {"synced": 2, "retired": 0}), _FakeResp(200, {"requested": 1, "skipped": []})]
        with patch("requests.post", side_effect=respostas) as mock_post:
            atz.solicitar(self.cliente, "1.7.0")
        urls = [c.args[0] for c in mock_post.call_args_list]
        self.assertEqual(urls, [
            "https://loja.ararasuite.com.br/v1/cp/agent-packages:sync",
            "https://loja.ararasuite.com.br/v1/cp/agent-update:request",
        ])

    def test_push_previo_falhou_nao_pede(self):
        with patch("requests.post", return_value=_FakeResp(401, {"error": "unauthorized"})) as mock_post:
            with self.assertRaises(atz.Recusa):
                atz.solicitar(self.cliente, "1.7.0")
        self.assertEqual(mock_post.call_count, 1)

    def test_recusa_versao_fora_da_lista(self):
        with patch("requests.post") as mock_post:
            with self.assertRaisesMessage(atz.Recusa, "1.9.0"):
                atz.solicitar(self.cliente, "1.9.0")
            with self.assertRaises(atz.Recusa):
                atz.solicitar(self.cliente, "1.7.0", "agora")
        mock_post.assert_not_called()

    def test_erp_antigo_404(self):
        self._marcar_sincronizado()
        with patch("requests.post", return_value=_FakeResp(404, text="Not Found")):
            with self.assertRaisesMessage(atz.Recusa, "atualize o ERP"):
                atz.solicitar(self.cliente, "1.7.0")

    def test_package_not_allowed(self):
        self._marcar_sincronizado()
        resp = _FakeResp(409, {"error": "package_not_allowed", "version": "1.7.0"})
        with patch("requests.post", return_value=resp):
            with self.assertRaisesMessage(atz.Recusa, "Sincronizar Versões"):
                atz.solicitar(self.cliente, "1.7.0")

    def test_sem_conexao(self):
        self._marcar_sincronizado()
        with patch("requests.post", side_effect=requests.exceptions.ConnectionError("x")):
            with self.assertRaisesMessage(atz.Recusa, "Não foi possível conectar"):
                atz.solicitar(self.cliente, "1.7.0")

    def test_sem_segredo(self):
        Cliente.objects.filter(pk=self.cliente.pk).update(integracao_secret="")
        self.cliente.refresh_from_db()
        with self.assertRaisesMessage(atz.Recusa, "Aplicar Configurações"):
            atz.solicitar(self.cliente, "1.7.0")

    def test_cancelar(self):
        with patch("requests.post", return_value=_FakeResp(200, {"cancelled": 1})) as mock_post:
            self.assertEqual(atz.cancelar(self.cliente, ["agent-01"]), 1)
        self.assertEqual(mock_post.call_args.args[0], "https://loja.ararasuite.com.br/v1/cp/agent-update:cancel")
        self.assertEqual(mock_post.call_args.kwargs["json"]["instance_ids"], ["agent-01"])


class ColetaPendenteTests(_Base):
    def test_cp_pull_grava_e_limpa_pedido_pendente(self):
        agora = timezone.now().isoformat()
        item = {"instance_id": "agent-01", "agent_version": "1.6.0", "active": True,
                "pending_update_version": "1.7.0", "pending_update_confirmation_mode": "confirm",
                "pending_update_requested_at": agora, "pending_update_scheduled_at": agora}
        corpo = {"status": "ok", "erp_version": "0.0.100", "instalacoes": [item]}
        with patch("requests.get", return_value=_FakeResp(200, corpo)):
            ColetorVersoes(self.cliente).coletar()
        self.inst.refresh_from_db()
        self.assertEqual(self.inst.atualizacao_pendente_versao, "1.7.0")
        self.assertEqual(self.inst.atualizacao_pendente_modo, "confirm")
        self.assertIsNotNone(self.inst.atualizacao_pendente_agendada_para)

        # ERP antigo (sem os campos) ou pedido já aplicado -> vazio.
        corpo["instalacoes"] = [{"instance_id": "agent-01", "agent_version": "1.7.0", "active": True}]
        with patch("requests.get", return_value=_FakeResp(200, corpo)):
            ColetorVersoes(self.cliente).coletar()
        self.inst.refresh_from_db()
        self.assertEqual(self.inst.atualizacao_pendente_versao, "")
        self.assertIsNone(self.inst.atualizacao_pendente_em)


@patch("registry.tasks.task_coletar_versoes_cliente.delay")
class AdminTests(_Base):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_superuser("adm", "adm@example.invalid", "x")
        self.http = Client()
        self.http.force_login(self.user)
        self.url = reverse("admin:registry_cliente_atualizar_agente", args=[self.cliente.pk])
        self.url_cancelar = reverse("admin:registry_cliente_cancelar_atualizacao_agente", args=[self.cliente.pk])
        self.url_change = reverse("admin:registry_cliente_change", args=[self.cliente.pk])

    def test_aba_versoes_mostra_botoes(self, _delay):
        html = self.http.get(self.url_change).content.decode()
        self.assertIn("⇪ Atualizar todas", html)
        self.assertIn(f"{self.url}?instalacao=agent-01", html)

    def test_aba_versoes_mostra_pendente_e_cancelar(self, _delay):
        InstalacaoAgente.objects.filter(pk=self.inst.pk).update(
            atualizacao_pendente_versao="1.7.0", atualizacao_pendente_modo="auto",
            atualizacao_pendente_em=timezone.now())
        html = self.http.get(self.url_change).content.decode()
        self.assertIn("⏳ 1.7.0 · imediata", html)
        self.assertIn("cancelarAtualizacaoAgente(", html)

    def test_sem_segredo_sem_botoes(self, _delay):
        Cliente.objects.filter(pk=self.cliente.pk).update(integracao_secret="")
        html = self.http.get(self.url_change).content.decode()
        self.assertNotIn("⇪ Atualizar todas", html)
        resp = self.http.get(self.url)
        self.assertRedirects(resp, self.url_change, fetch_redirect_response=False)

    def test_confirmacao_lista_versoes_e_instalacoes(self, _delay):
        resp = self.http.get(self.url + "?instalacao=agent-01")
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        self.assertIn('<option value="1.7.0" selected>', html)
        self.assertNotIn('value="1.9.0"', html)
        self.assertIn('name="instalacao" value="agent-01"', html)
        self.assertIn("Centro", html)

    def test_post_pede_e_volta_para_o_cliente(self, delay):
        with patch("registry.cp_atualizacao_agente.solicitar", return_value=(1, [])) as sol:
            resp = self.http.post(self.url, {"versao": "1.7.0", "modo": "confirm", "instalacao": "agent-01"})
        self.assertRedirects(resp, self.url_change + "?coletando=1", fetch_redirect_response=False)
        args, kwargs = sol.call_args
        self.assertEqual(args[1:], ("1.7.0", "confirm"))
        self.assertEqual(kwargs["instance_ids"], ["agent-01"])
        delay.assert_called_once_with(str(self.cliente.pk))

    def test_post_recusado_volta_para_a_confirmacao(self, delay):
        with patch("registry.cp_atualizacao_agente.solicitar", side_effect=atz.Recusa("não deu")):
            resp = self.http.post(self.url, {"versao": "1.7.0", "modo": "confirm"})
        self.assertRedirects(resp, self.url, fetch_redirect_response=False)
        delay.assert_not_called()

    def test_bloqueado_com_migracao_ativa(self, _delay):
        with patch("registry.admin._migracao_ativa", return_value=True), \
                patch("registry.cp_atualizacao_agente.solicitar") as sol:
            resp = self.http.post(self.url, {"versao": "1.7.0", "modo": "confirm"})
        self.assertRedirects(resp, self.url_change, fetch_redirect_response=False)
        sol.assert_not_called()

    def test_sem_permissao_de_alterar(self, _delay):
        from django.contrib.auth.models import Permission
        fraco = User.objects.create_user("ver", "ver@example.invalid", "x", is_staff=True)
        fraco.user_permissions.add(Permission.objects.get(codename="view_cliente"))
        self.http.force_login(fraco)
        self.assertEqual(self.http.get(self.url).status_code, 403)
        self.assertEqual(self.http.post(self.url_cancelar, {}).status_code, 403)

    def test_cancelar_exige_post(self, delay):
        self.assertEqual(self.http.get(self.url_cancelar).status_code, 405)
        with patch("registry.cp_atualizacao_agente.cancelar", return_value=1) as canc:
            resp = self.http.post(self.url_cancelar, {"instalacao": "agent-01"})
        self.assertRedirects(resp, self.url_change + "?coletando=1", fetch_redirect_response=False)
        canc.assert_called_once()
        self.assertEqual(canc.call_args.args[1], ["agent-01"])
