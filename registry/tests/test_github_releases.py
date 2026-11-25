from unittest.mock import patch

from django.test import TestCase

from registry.models import VersaoAgente


def _fake_release(tag, draft=False, prerelease=False, has_assets=True):
    versao = tag.lstrip("v")
    assets = []
    if has_assets:
        assets = [
            {
                "name": f"pdv-local-{tag}.zip",
                "browser_download_url": f"https://example.invalid/{tag}/pdv-local-{tag}.zip",
            },
            {
                "name": f"pdv-local-{tag}.zip.sha256",
                "browser_download_url": f"https://example.invalid/{tag}/pdv-local-{tag}.zip.sha256",
            },
        ]
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": prerelease,
        "body": f"Notas da {versao}",
        "assets": assets,
    }


class _FakeResponse:
    def __init__(self, json_data=None, text_data=""):
        self._json_data = json_data
        self.text = text_data

    def raise_for_status(self):
        pass

    def json(self):
        return self._json_data


class SyncVersoesFromGithubTests(TestCase):
    """registry.github_releases.sync_versoes_from_github -- varredura dos
    Releases do GitHub que alimenta o botao "Verificar novas versoes" na
    tela Clientes > Versoes do Agente. requests.get mockado -- nunca bate na
    API real do GitHub num teste."""

    def test_creates_versoes_for_each_release_with_zip_and_sha256(self):
        releases = [_fake_release("v1.6.0"), _fake_release("v1.5.1")]

        def fake_get(url, *args, **kwargs):
            if url.endswith("/releases"):
                return _FakeResponse(json_data=releases)
            return _FakeResponse(text_data=f"{'B' * 64}  pdv-local-v1.6.0.zip")

        with patch("registry.github_releases.requests.get", side_effect=fake_get):
            from registry.github_releases import sync_versoes_from_github
            resultado = sync_versoes_from_github()

        self.assertCountEqual(resultado["criadas"], ["1.6.0", "1.5.1"])
        self.assertEqual(VersaoAgente.objects.count(), 2)
        v160 = VersaoAgente.objects.get(versao="1.6.0")
        self.assertEqual(v160.sha256, "B" * 64)
        self.assertEqual(v160.release_notes, "Notas da 1.6.0")

    def test_skips_draft_and_prerelease(self):
        releases = [_fake_release("v1.7.0", draft=True), _fake_release("v1.6.0-beta", prerelease=True)]

        def fake_get(url, *args, **kwargs):
            return _FakeResponse(json_data=releases)

        with patch("registry.github_releases.requests.get", side_effect=fake_get):
            from registry.github_releases import sync_versoes_from_github
            resultado = sync_versoes_from_github()

        self.assertEqual(resultado["criadas"], [])
        self.assertEqual(VersaoAgente.objects.count(), 0)

    def test_ignores_release_without_zip_asset(self):
        releases = [_fake_release("v1.6.0", has_assets=False)]

        def fake_get(url, *args, **kwargs):
            return _FakeResponse(json_data=releases)

        with patch("registry.github_releases.requests.get", side_effect=fake_get):
            from registry.github_releases import sync_versoes_from_github
            resultado = sync_versoes_from_github()

        self.assertEqual(resultado["criadas"], [])
        self.assertEqual(len(resultado["ignoradas"]), 1)
        self.assertEqual(resultado["ignoradas"][0][0], "1.6.0")

    def test_does_not_overwrite_manually_set_erp_minimo_on_resync(self):
        VersaoAgente.objects.create(
            versao="1.6.0", download_url="http://old/1.6.0.zip", sha256="A" * 64, erp_minimo="0.0.90",
        )
        releases = [_fake_release("v1.6.0")]

        def fake_get(url, *args, **kwargs):
            if url.endswith("/releases"):
                return _FakeResponse(json_data=releases)
            return _FakeResponse(text_data=f"{'C' * 64}  pdv-local-v1.6.0.zip")

        with patch("registry.github_releases.requests.get", side_effect=fake_get):
            from registry.github_releases import sync_versoes_from_github
            resultado = sync_versoes_from_github()

        self.assertEqual(resultado["atualizadas"], ["1.6.0"])
        versao_agente = VersaoAgente.objects.get(versao="1.6.0")
        self.assertEqual(versao_agente.sha256, "C" * 64)  # atualizou o que o GitHub sabe
        self.assertEqual(versao_agente.erp_minimo, "0.0.90")  # preservou o que so o admin sabe


class VerificacaoAgendadaTests(TestCase):
    """Rodada agendada (task_verificar_versoes_agente_github, so_novas=True): so cadastra tag que ainda
    nao esta no catalogo -- nao reativa versao aposentada nem baixa o .sha256 de novo."""

    def _fake_get(self, releases, chamadas):
        def fake_get(url, *args, **kwargs):
            chamadas.append(url)
            if url.endswith("/releases"):
                return _FakeResponse(json_data=releases)
            return _FakeResponse(text_data=f"{'C' * 64}  pacote.zip")
        return fake_get

    def test_so_cadastra_versoes_novas_e_nao_mexe_nas_existentes(self):
        VersaoAgente.objects.create(
            versao="1.5.0", download_url="https://example.invalid/antiga.zip",
            sha256="A" * 64, ativo=False,
        )
        releases = [_fake_release("v1.6.0"), _fake_release("v1.5.0")]
        chamadas = []

        with patch("registry.github_releases.requests.get", side_effect=self._fake_get(releases, chamadas)):
            from registry.tasks import task_verificar_versoes_agente_github
            resultado = task_verificar_versoes_agente_github()

        self.assertEqual(resultado["criadas"], ["1.6.0"])
        self.assertEqual(resultado["atualizadas"], [])
        antiga = VersaoAgente.objects.get(versao="1.5.0")
        self.assertFalse(antiga.ativo)
        self.assertEqual(antiga.sha256, "A" * 64)
        self.assertEqual(antiga.download_url, "https://example.invalid/antiga.zip")
        self.assertFalse(any("v1.5.0" in url for url in chamadas))
        self.assertTrue(VersaoAgente.objects.get(versao="1.6.0").ativo)

    def test_tarefa_periodica_agendada_pela_migration(self):
        from django_celery_beat.models import PeriodicTask
        tarefa = PeriodicTask.objects.get(task="registry.tasks.task_verificar_versoes_agente_github")
        self.assertTrue(tarefa.enabled)
        self.assertEqual((tarefa.interval.every, tarefa.interval.period), (30, "minutes"))


class AssetEmUploadTests(TestCase):
    def test_release_com_pacote_ainda_subindo_fica_para_a_proxima_rodada(self):
        release = _fake_release("v1.7.0")
        release["assets"][0]["state"] = "starter"
        releases = [release]

        def fake_get(url, *args, **kwargs):
            if url.endswith("/releases"):
                return _FakeResponse(json_data=releases)
            return _FakeResponse(text_data=f"{'D' * 64}  pacote.zip")

        with patch("registry.github_releases.requests.get", side_effect=fake_get):
            from registry.github_releases import sync_versoes_from_github
            resultado = sync_versoes_from_github(so_novas=True)

        self.assertEqual(resultado["criadas"], [])
        self.assertFalse(VersaoAgente.objects.filter(versao="1.7.0").exists())


class MigrationAgendamentoTests(TestCase):
    def test_agendar_tolera_intervalo_de_30_minutos_duplicado(self):
        import importlib
        from django.apps import apps as django_apps
        from django_celery_beat.models import IntervalSchedule, PeriodicTask

        mig = importlib.import_module("registry.migrations.0037_agenda_versoes_agente_github")
        PeriodicTask.objects.filter(task=mig.TASK).delete()
        IntervalSchedule.objects.create(every=30, period="minutes")
        IntervalSchedule.objects.create(every=30, period="minutes")

        mig.agendar(django_apps, None)

        tarefa = PeriodicTask.objects.get(task=mig.TASK)
        self.assertEqual((tarefa.interval.every, tarefa.interval.period), (30, "minutes"))

    def test_agendar_nao_reativa_tarefa_desligada(self):
        import importlib
        from django.apps import apps as django_apps
        from django_celery_beat.models import PeriodicTask

        mig = importlib.import_module("registry.migrations.0037_agenda_versoes_agente_github")
        PeriodicTask.objects.filter(task=mig.TASK).update(enabled=False)

        mig.agendar(django_apps, None)

        self.assertEqual(PeriodicTask.objects.filter(task=mig.TASK).count(), 1)
        self.assertFalse(PeriodicTask.objects.get(task=mig.TASK).enabled)


class VarreduraCompletaNaoReativaTests(TestCase):
    """Botao "Verificar novas versoes no GitHub" (varredura completa, so_novas=False): corrige URL/SHA256/notas
    de uma versao ja cadastrada, mas nunca reativa uma versao aposentada."""

    def test_versao_aposentada_continua_aposentada_e_metadados_sao_corrigidos(self):
        VersaoAgente.objects.create(
            versao="1.6.0", download_url="https://example.invalid/antiga.zip",
            sha256="A" * 64, ativo=False,
        )
        releases = [_fake_release("v1.6.0")]

        def fake_get(url, *args, **kwargs):
            if url.endswith("/releases"):
                return _FakeResponse(json_data=releases)
            return _FakeResponse(text_data=f"{'E' * 64}  pdv-local-v1.6.0.zip")

        with patch("registry.github_releases.requests.get", side_effect=fake_get):
            from registry.github_releases import sync_versoes_from_github
            resultado = sync_versoes_from_github()

        self.assertEqual(resultado["atualizadas"], ["1.6.0"])
        v = VersaoAgente.objects.get(versao="1.6.0")
        self.assertFalse(v.ativo)
        self.assertEqual(v.sha256, "E" * 64)
        self.assertTrue(v.download_url.endswith("pdv-local-v1.6.0.zip"))


class VarreduraSemMudancaTests(TestCase):
    def test_versao_igual_ao_github_nao_e_regravada(self):
        from django.db.models.signals import post_save

        releases = [_fake_release("v1.6.0")]

        def fake_get(url, *args, **kwargs):
            if url.endswith("/releases"):
                return _FakeResponse(json_data=releases)
            return _FakeResponse(text_data=f"{'F' * 64}  pdv-local-v1.6.0.zip")

        from registry.github_releases import sync_versoes_from_github
        with patch("registry.github_releases.requests.get", side_effect=fake_get):
            primeira = sync_versoes_from_github()
        self.assertEqual(primeira["criadas"], ["1.6.0"])

        salvos = []
        receptor = lambda sender, instance, **kw: salvos.append(instance.versao)  # noqa: E731
        post_save.connect(receptor, sender=VersaoAgente)
        try:
            with patch("registry.github_releases.requests.get", side_effect=fake_get):
                segunda = sync_versoes_from_github()
        finally:
            post_save.disconnect(receptor, sender=VersaoAgente)

        self.assertEqual((segunda["criadas"], segunda["atualizadas"]), ([], []))
        self.assertEqual(salvos, [])


class BotaoVerificarGithubTests(TestCase):
    def setUp(self):
        from django.contrib.auth.models import User
        from django.urls import reverse
        self.url = reverse("admin:registry_versaoagente_verificar_github")
        self.admin = User.objects.create_superuser("adm-gh", "a@example.invalid", "x")
        self.staff = User.objects.create_user("staff-gh", "s@example.invalid", "x", is_staff=True)

    def test_get_nao_grava_nada(self):
        self.client.force_login(self.admin)
        with patch("registry.github_releases.sync_versoes_from_github") as sync:
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        sync.assert_not_called()

    def test_post_sem_permissao_e_negado(self):
        self.client.force_login(self.staff)
        with patch("registry.github_releases.sync_versoes_from_github") as sync:
            response = self.client.post(self.url)
        self.assertEqual(response.status_code, 403)
        sync.assert_not_called()

    def test_post_com_permissao_verifica(self):
        self.client.force_login(self.admin)
        with patch("registry.github_releases.sync_versoes_from_github",
                   return_value={"criadas": ["1.9.9"], "atualizadas": [], "ignoradas": []}) as sync:
            response = self.client.post(self.url)
        self.assertEqual(response.status_code, 302)
        sync.assert_called_once_with()

    def test_tela_mostra_o_botao_como_formulario_post(self):
        from django.urls import reverse
        self.client.force_login(self.admin)
        html = self.client.get(reverse("admin:registry_versaoagente_changelist")).content.decode()
        self.assertIn(f'<form method="post" action="{self.url}"', html)


def _get_releases(releases):
    def fake_get(url, *args, **kwargs):
        if url.endswith("/releases"):
            return _FakeResponse(json_data=releases)
        return _FakeResponse(text_data=f"{'9' * 64}  pacote.zip")
    return fake_get


class RodadaAgendadaSoVersoesMaioresTests(TestCase):
    """A rodada agendada so cadastra versao maior que a maior do catalogo: versao excluida de proposito ou
    release antigo nunca cadastrado nao voltam sozinhos como ativos para os clientes automaticos."""

    def _rodar(self, releases):
        from registry.github_releases import sync_versoes_from_github
        with patch("registry.github_releases.requests.get", side_effect=_get_releases(releases)):
            return sync_versoes_from_github(so_novas=True)

    def test_release_antigo_fora_do_catalogo_nao_entra(self):
        VersaoAgente.objects.create(versao="1.6.58", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        # 1.6.40 nunca foi cadastrada; continua publicada no GitHub.
        resultado = self._rodar([_fake_release("v1.6.58"), _fake_release("v1.6.40")])
        self.assertEqual(resultado["criadas"], [])
        self.assertFalse(VersaoAgente.objects.filter(versao="1.6.40").exists())

    def test_so_cadastra_as_maiores_que_a_maior_do_catalogo(self):
        VersaoAgente.objects.create(versao="1.6.57", download_url="https://example.invalid/a.zip", sha256="A" * 64,
                                    ativo=False)
        resultado = self._rodar([_fake_release("v1.6.59"), _fake_release("v1.6.58"), _fake_release("v1.6.57"),
                                 _fake_release("v1.6.10")])
        self.assertEqual(sorted(resultado["criadas"]), ["1.6.58", "1.6.59"])
        self.assertFalse(VersaoAgente.objects.filter(versao="1.6.10").exists())

    def test_comparacao_e_numerica_e_nao_por_texto(self):
        VersaoAgente.objects.create(versao="1.6.9", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        resultado = self._rodar([_fake_release("v1.6.10"), _fake_release("v1.6.9"), _fake_release("v1.6.8")])
        self.assertEqual(resultado["criadas"], ["1.6.10"])

    def test_catalogo_vazio_cadastra_so_o_mais_recente(self):
        resultado = self._rodar([_fake_release("v1.6.58"), _fake_release("v1.6.57"), _fake_release("v1.6.56")])
        self.assertEqual(resultado["criadas"], ["1.6.58"])
        self.assertEqual(VersaoAgente.objects.count(), 1)

    def test_versao_digitada_errado_trava_ate_corrigir_o_campo_versao(self):
        VersaoAgente.objects.create(versao="1.6.58", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        # "1.60.0" digitada a mao no lugar de "1.6.0" e aposentada.
        errada = VersaoAgente.objects.create(versao="1.60.0", download_url="https://example.invalid/b.zip",
                                             sha256="B" * 64, ativo=False)
        releases = [_fake_release("v1.6.59"), _fake_release("v1.6.58")]
        self.assertEqual(self._rodar(releases)["criadas"], [])

        errada.versao = "1.6.0"
        errada.save()
        self.assertEqual(self._rodar(releases)["criadas"], ["1.6.59"])

    def test_release_mais_novo_apagado_no_github_nao_traz_os_intermediarios(self):
        VersaoAgente.objects.create(versao="1.6.50", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        VersaoAgente.objects.create(versao="1.6.58", download_url="https://example.invalid/b.zip", sha256="B" * 64)
        # v1.6.58 foi apagado do GitHub; 1.6.51..1.6.57 nunca foram cadastrados.
        resultado = self._rodar([_fake_release(f"v1.6.{n}") for n in range(57, 49, -1)])
        self.assertEqual(resultado["criadas"], [])

    def test_maior_do_catalogo_fora_da_lista_do_github_continua_sendo_o_piso(self):
        # 1.6.58 cadastrada (ex.: pelo comando) e fora dos ultimos releases listados; 1.6.40 tambem cadastrada.
        VersaoAgente.objects.create(versao="1.6.40", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        VersaoAgente.objects.create(versao="1.6.58", download_url="https://example.invalid/b.zip", sha256="B" * 64)
        resultado = self._rodar([_fake_release("v1.6.59"), _fake_release("v1.6.45"), _fake_release("v1.6.40")])
        self.assertEqual(resultado["criadas"], ["1.6.59"])
        self.assertFalse(VersaoAgente.objects.filter(versao="1.6.45").exists())

    def test_tag_fora_do_padrao_gera_aviso(self):
        VersaoAgente.objects.create(versao="1.6.0", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        resultado = self._rodar([_fake_release("V1.6.60")])
        self.assertEqual(resultado["criadas"], [])
        self.assertEqual([v for v, _ in resultado["ignoradas"]], ["V1.6.60"])

    def test_tag_fora_do_padrao_antiga_nao_avisa(self):
        VersaoAgente.objects.create(versao="1.6.0", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        resultado = self._rodar([_fake_release("v1.6.1"), _fake_release("v1.5")])
        self.assertEqual(resultado["ignoradas"], [])

    def test_release_antigo_com_outro_nome_de_pacote_ainda_e_achado(self):
        release = _fake_release("v1.7.0")
        release["assets"][0]["name"] = "pdv-local-1.7.0.zip"
        release["assets"][1]["name"] = "pdv-local-1.7.0.zip.sha256"
        VersaoAgente.objects.create(versao="1.6.0", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        self.assertEqual(self._rodar([release])["criadas"], ["1.7.0"])

    def test_outro_zip_no_release_nao_empresta_a_url(self):
        VersaoAgente.objects.create(versao="1.6.0", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        release = _fake_release("v1.7.0")
        release["assets"].insert(0, {"name": "outro-pacote.zip", "browser_download_url": "https://example.invalid/outro.zip"})
        resultado = self._rodar([release])
        self.assertEqual(resultado["criadas"], ["1.7.0"])
        self.assertTrue(VersaoAgente.objects.get(versao="1.7.0").download_url.endswith("pdv-local-v1.7.0.zip"))

    def test_tag_fora_do_padrao_semver_e_ignorada(self):
        VersaoAgente.objects.create(versao="1.6.0", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        resultado = self._rodar([_fake_release("v2.0.0-beta")])
        self.assertEqual(resultado["criadas"], [])


class FalhaAoEnfileirarEnvioTests(TestCase):
    def test_sha256_invalido_em_versao_ja_cadastrada_e_ignorado_sem_dizer_que_gravou(self):
        VersaoAgente.objects.create(
            versao="1.6.50", download_url="https://example.invalid/pdv-local-v1.6.50.zip", sha256="A" * 64,
        )

        def fake_get(url, *args, **kwargs):
            if url.endswith("/releases"):
                return _FakeResponse(json_data=[_fake_release("v1.6.50")])
            return _FakeResponse(text_data="nao-e-um-hash  pacote.zip")

        from registry.github_releases import sync_versoes_from_github
        with patch("registry.github_releases.requests.get", side_effect=fake_get):
            resultado = sync_versoes_from_github()

        self.assertEqual((resultado["criadas"], resultado["atualizadas"], resultado["envio_falhou"]), ([], [], []))
        self.assertEqual([v for v, _ in resultado["ignoradas"]], ["1.6.50"])
        self.assertEqual(VersaoAgente.objects.get(versao="1.6.50").sha256, "A" * 64)


class ExclusaoBloqueadaTests(TestCase):
    def test_superusuario_nao_pode_excluir_versao(self):
        from django.contrib.admin.sites import site
        from django.contrib.auth.models import User
        from django.test import RequestFactory
        admin_user = User.objects.create_superuser("adm-del", "d@example.invalid", "x")
        request = RequestFactory().get("/")
        request.user = admin_user
        v = VersaoAgente.objects.create(versao="1.0.0", download_url="https://example.invalid/a.zip", sha256="A" * 64)

        self.assertFalse(site._registry[VersaoAgente].has_delete_permission(request, v))
        self.client.force_login(admin_user)
        from django.urls import reverse
        response = self.client.post(reverse("admin:registry_versaoagente_delete", args=[v.pk]), {"post": "yes"})
        self.assertEqual(response.status_code, 403)
        self.assertTrue(VersaoAgente.objects.filter(pk=v.pk).exists())


class BotaoSoParaQuemPodeTests(TestCase):
    def test_staff_so_com_visualizacao_nao_ve_o_botao(self):
        from django.contrib.auth.models import Permission, User
        from django.urls import reverse
        staff = User.objects.create_user("so-ver", "v@example.invalid", "x", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename="view_versaoagente"))
        self.client.force_login(staff)

        html = self.client.get(reverse("admin:registry_versaoagente_changelist")).content.decode()

        self.assertNotIn(reverse("admin:registry_versaoagente_verificar_github"), html)


class VersaoDaTagTests(TestCase):
    def test_conversao_unica(self):
        from registry.github_releases import _versao_da_tag
        self.assertEqual(_versao_da_tag({"tag_name": "v1.6.58"}), "1.6.58")
        self.assertEqual(_versao_da_tag({"tag_name": " v1.6.58 "}), "1.6.58")
        self.assertEqual(_versao_da_tag({"tag_name": "1.6.58"}), "1.6.58")
        self.assertEqual(_versao_da_tag({"tag_name": None}), "")


class MigrationReversaoTests(TestCase):
    def test_desagendar_nao_apaga_tarefa_homonima_de_outra_task(self):
        import importlib
        from django.apps import apps as django_apps
        from django_celery_beat.models import IntervalSchedule, PeriodicTask

        mig = importlib.import_module("registry.migrations.0037_agenda_versoes_agente_github")
        PeriodicTask.objects.filter(name=mig.NOME).delete()
        intervalo = IntervalSchedule.objects.create(every=1, period="hours")
        PeriodicTask.objects.create(name=mig.NOME, task="registry.tasks.outra_coisa", interval=intervalo)

        mig.desagendar(django_apps, None)

        self.assertTrue(PeriodicTask.objects.filter(name=mig.NOME, task="registry.tasks.outra_coisa").exists())


class NotasLongasDoCiTests(TestCase):
    def test_notas_maiores_que_2000_gravadas_pelo_ci_nao_forcam_regravacao(self):
        from django.db.models.signals import post_save
        release = _fake_release("v1.6.0")
        release["body"] = "x" * 3000
        VersaoAgente.objects.create(
            versao="1.6.0", download_url=release["assets"][0]["browser_download_url"], sha256="9" * 64,
            release_notes="x" * 3000,
        )
        salvos = []
        receptor = lambda sender, instance, **kw: salvos.append(instance.versao)  # noqa: E731
        post_save.connect(receptor, sender=VersaoAgente)
        try:
            from registry.github_releases import sync_versoes_from_github
            with patch("registry.github_releases.requests.get", side_effect=_get_releases([release])):
                resultado = sync_versoes_from_github()
        finally:
            post_save.disconnect(receptor, sender=VersaoAgente)
        self.assertEqual((resultado["atualizadas"], salvos), ([], []))


class PacoteCertoAindaSubindoTests(TestCase):
    def test_outro_zip_pronto_nao_substitui_o_pacote_que_ainda_sobe(self):
        from registry.github_releases import sync_versoes_from_github
        VersaoAgente.objects.create(versao="1.6.0", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        release = _fake_release("v1.7.0")
        release["assets"][0]["state"] = "open"
        release["assets"].append({"name": "instalador.zip", "browser_download_url": "https://example.invalid/i.zip"})
        with patch("registry.github_releases.requests.get", side_effect=_get_releases([release])):
            resultado = sync_versoes_from_github(so_novas=True)
        self.assertEqual(resultado["criadas"], [])
        self.assertFalse(VersaoAgente.objects.filter(versao="1.7.0").exists())


class CiCadastraNoMeioDaVarreduraTests(TestCase):
    def test_rodada_agendada_nao_sobrescreve_o_que_o_ci_gravou(self):
        from registry import github_releases
        VersaoAgente.objects.create(versao="1.6.0", download_url="https://example.invalid/a.zip", sha256="A" * 64)
        release = _fake_release("v1.8.0")

        def sha_e_ci(asset):
            VersaoAgente.objects.create(versao="1.8.0", download_url="https://example.invalid/ci.zip",
                                        sha256="C" * 64, release_notes="n" * 3000)
            return "9" * 64

        with patch("registry.github_releases.requests.get", side_effect=_get_releases([release])), \
                patch("registry.github_releases._fetch_sha256_content", side_effect=sha_e_ci):
            resultado = github_releases.sync_versoes_from_github(so_novas=True)

        self.assertEqual((resultado["criadas"], resultado["atualizadas"]), ([], []))
        v = VersaoAgente.objects.get(versao="1.8.0")
        self.assertEqual((v.download_url, len(v.release_notes)), ("https://example.invalid/ci.zip", 3000))
