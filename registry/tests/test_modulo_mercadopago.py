from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.core.management import call_command
from django.test import TestCase

from registry.models import Cliente, Modulo, Plano

renomear = import_module("registry.migrations.0046_modulo_mercadopago").renomear


class ModuloMercadoPagoTests(TestCase):
    def test_banco_novo_so_tem_o_nome_novo(self):
        call_command("carregar_dados_iniciais")
        self.assertEqual(Modulo.objects.get(pk="mercadopago").nome, "Mercado Pago")
        self.assertFalse(Modulo.objects.filter(pk="pagamentos").exists())

    def test_leva_clientes_planos_preco_e_situacao(self):
        call_command("carregar_dados_iniciais")
        Modulo.objects.filter(pk="mercadopago").delete()
        antigo = Modulo.objects.create(slug="pagamentos", nome="Pagamentos online", preco_mensal=Decimal("49.90"), ativo=False)
        plano = Plano.objects.get(pk="pro")
        plano.modulos_inclusos.add(antigo)
        com = Cliente.objects.create(nome="Com", slug="com", subdominio="com", cnpj="11222333000181", plano=plano)
        com.modulos_ativos.add(antigo, Modulo.objects.get(pk="financeiro"))
        sem = Cliente.objects.create(nome="Sem", slug="sem", subdominio="sem", cnpj="11444777000161", plano=plano)

        renomear(apps, None)
        renomear(apps, None)  # repetir não muda nada

        novo = Modulo.objects.get(pk="mercadopago")
        self.assertEqual((novo.preco_mensal, novo.ativo), (Decimal("49.90"), False))
        self.assertFalse(Modulo.objects.filter(pk="pagamentos").exists())
        self.assertEqual(set(com.modulos_ativos.values_list("slug", flat=True)), {"mercadopago", "financeiro"})
        self.assertFalse(sem.modulos_ativos.exists())
        self.assertIn(novo, plano.modulos_inclusos.all())
