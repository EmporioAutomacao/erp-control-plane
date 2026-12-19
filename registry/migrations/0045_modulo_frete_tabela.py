"""Cria o módulo Tabela de frete (frete_tabela) nos CPs já instalados.

O fixture initial_data.json só vale para instalações novas. Contratado à parte,
em Cliente.modulos_ativos; no ERP (>= 1.29.0) libera Vendas > Tabelas de frete e
a cotação pela tabela própria no carrinho do site, na página do produto e no
orçamento/venda. Sem o módulo, a tabela não aparece nem cota.
"""

from django.db import migrations

SLUG = "frete_tabela"


def criar(apps, schema_editor):
    Modulo = apps.get_model("registry", "Modulo")
    Modulo.objects.get_or_create(
        slug=SLUG,
        defaults={
            "nome": "Tabela de frete",
            "descricao": (
                "Frete próprio por serviço, faixa de CEP e peso (Correios sem contrato, transportadora sem API), "
                "importado por CSV: cota no carrinho do site, na página do produto e no orçamento/venda."
            ),
            "preco_mensal": 0,
            "ativo": True,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("registry", "0044_modulo_pagamentos"),
    ]

    operations = [
        # Desfazer não apaga: clientes podem já ter o módulo contratado.
        migrations.RunPython(criar, migrations.RunPython.noop),
    ]
