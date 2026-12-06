from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from registry.models import Cliente, HostInfraestrutura, Modulo, Plano, Regiao


class CadastroProvisionaComOsModulosDoPlanoTests(TestCase):
    """O provisionamento é enfileirado no commit e lê `modulos_ativos`: o cadastro cria o cliente e grava os
    módulos na mesma transação, senão a task saía antes do set() e o cliente nascia sem os módulos do plano."""

    def test_task_de_provisionamento_ja_ve_os_modulos_do_plano(self):
        modulo = Modulo.objects.create(slug="estoque-lp", nome="Estoque LP")
        plano = Plano.objects.create(slug="plano-lp", nome="Plano LP", preco_mensal="10.00", ativo=True)
        plano.modulos_inclusos.add(modulo)
        vistos = []

        def provisionar(cliente_id):
            vistos.append(list(Cliente.objects.get(pk=cliente_id).modulos_ativos.values_list("slug", flat=True)))

        with patch("registry.tasks.task_provisionar_cliente.delay", side_effect=provisionar), \
                patch("registry.tasks.task_enviar_email_boas_vindas.delay"), \
                self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("landing:cadastro"), {
                "nome": "Loja LP", "cnpj": "11.222.333/0001-81", "email": "lp@example.invalid",
                "telefone": "", "slug": "loja-lp", "plano": plano.pk,
            })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(vistos, [["estoque-lp"]])


class CadastroEscolheOHostTests(TestCase):
    def test_cliente_do_site_vai_para_o_host_marcado(self):
        Regiao.objects.get_or_create(slug="hostinger", defaults={"nome": "Hostinger"})
        HostInfraestrutura.objects.create(nome="a-primeiro", ip="10.0.0.1", regiao_id="anapolis")
        marcado = HostInfraestrutura.objects.create(
            nome="h-marcado", ip="10.0.0.2", regiao_id="hostinger", recebe_novos_clientes=True)
        plano = Plano.objects.create(slug="plano-h", nome="Plano H", preco_mensal="10.00", ativo=True)

        with patch("registry.tasks.task_provisionar_cliente.delay"), \
                patch("registry.tasks.task_enviar_email_boas_vindas.delay"):
            response = self.client.post(reverse("landing:cadastro"), {
                "nome": "Loja H", "cnpj": "11.222.333/0001-81", "email": "h@example.invalid",
                "telefone": "", "slug": "loja-h", "plano": plano.pk,
            })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Cliente.objects.get(slug="loja-h").host, marcado)
