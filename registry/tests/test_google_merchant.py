from importlib import import_module
from urllib.parse import parse_qs, urlsplit

from django.apps import apps
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings

from registry.models import Cliente, Modulo, Plano
from registry.provisioning import MotorProvisionamento, credenciais_integracoes

CREDENCIAIS = {"GOOGLE_MERCHANT_CLIENT_ID": "id.apps.example", "GOOGLE_MERCHANT_CLIENT_SECRET": "segredo-x"}


class RelayGoogleTests(TestCase):
    """Os casos gerais do repasse (cliente desconhecido, state invalido...) estao em test_arpa_oauth.py."""

    URL = "/integracoes/google-merchant/oauth/callback/"
    NONCE = "Q2hhdmUtZGUtdGVzdGUtMTIz"

    def setUp(self):
        plano = Plano.objects.create(slug="p", nome="Plano", preco_mensal="0.00")
        self.cliente = Cliente.objects.create(
            slug="loja", nome="loja", cnpj="00.000.000/0001-00", email_contato="loja@example.invalid",
            subdominio="loja.ararasuite.com.br", plano=plano, status="ativo", versao_erp="1.0.0",
        )

    def test_repassa_para_o_erp_do_cliente_sem_o_resto(self):
        state = f"{self.cliente.id}.{self.NONCE}"
        resposta = self.client.get(
            self.URL, {"code": "4/0Ab_c", "state": state, "scope": "x", "iss": "https://accounts.google.com", "next": "//mal"},
        )
        self.assertEqual(resposta.status_code, 302)
        destino = urlsplit(resposta["Location"])
        self.assertEqual(
            (destino.scheme, destino.netloc, destino.path),
            ("https", "loja.ararasuite.com.br", "/google-merchant/oauth/retorno/"),
        )
        self.assertEqual({k: v[0] for k, v in parse_qs(destino.query).items()}, {"code": "4/0Ab_c", "state": state})
        self.assertEqual(resposta["Cache-Control"], "no-store")
        self.assertEqual(resposta["Referrer-Policy"], "no-referrer")

    def test_recusas_nao_redirecionam(self):
        casos = (
            ({"code": "a", "state": "sem-nonce"}, 400),
            ({"state": f"loja.{self.NONCE}"}, 400),
            ({"code": "a", "state": f"outra.{self.NONCE}"}, 404),
            ({"code": "a" * 2049, "state": f"loja.{self.NONCE}"}, 400),
        )
        for params, status in casos:
            with self.subTest(params=str(params)[:60]):
                resposta = self.client.get(self.URL, params)
                self.assertEqual(resposta.status_code, status)
                self.assertFalse(resposta.has_header("Location"))
                self.assertContains(resposta, "Google", status_code=status)
        self.assertEqual(self.client.post(self.URL).status_code, 405)


@override_settings(**CREDENCIAIS)
class CredenciaisTests(SimpleTestCase):
    def test_so_para_quem_contratou_e_com_o_par_completo(self):
        self.assertEqual(credenciais_integracoes(["ecommerce", "google_merchant"]), CREDENCIAIS)
        self.assertEqual(credenciais_integracoes(["ecommerce"]), {})
        with override_settings(GOOGLE_MERCHANT_CLIENT_SECRET=""):
            self.assertEqual(credenciais_integracoes(["google_merchant"]), {})


@override_settings(**CREDENCIAIS)
class AmbienteDoClienteTests(TestCase):
    def test_env_do_cliente(self):
        call_command("carregar_dados_iniciais")
        cliente = Cliente.objects.create(nome="C", slug="c", subdominio="c.x", cnpj="1", plano=Plano.objects.get(pk="pro"))
        motor = MotorProvisionamento.__new__(MotorProvisionamento)
        motor.cliente = cliente
        self.assertNotIn("GOOGLE_MERCHANT_CLIENT_SECRET", motor.montar_env({}))
        cliente.modulos_ativos.add(Modulo.objects.get(pk="google_merchant"))
        env = motor.montar_env({})
        self.assertEqual({k: env[k] for k in CREDENCIAIS}, CREDENCIAIS)


class ModuloTests(TestCase):
    def test_migration_cria_sem_sobrescrever(self):
        criar = import_module("registry.migrations.0048_modulo_google_merchant").criar
        Modulo.objects.filter(pk="google_merchant").update(preco_mensal="79.90")
        criar(apps, None)
        self.assertEqual(str(Modulo.objects.get(pk="google_merchant").preco_mensal), "79.90")
        Modulo.objects.filter(pk="google_merchant").delete()
        criar(apps, None)
        self.assertEqual(Modulo.objects.get(pk="google_merchant").nome, "Google Merchant")
        self.assertFalse(Plano.objects.filter(modulos_inclusos="google_merchant").exists())
