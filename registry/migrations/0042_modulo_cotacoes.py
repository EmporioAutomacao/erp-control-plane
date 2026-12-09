"""Cria o módulo Cotações de Compras (complemento de Compras) nos CPs já instalados.

O fixture initial_data.json só vale para instalações novas. Contratado à parte,
em Cliente.modulos_ativos; no ERP só aparece junto com o módulo Compras.
"""

from django.db import migrations

SLUG = "cotacoes"


def criar(apps, schema_editor):
    Modulo = apps.get_model("registry", "Modulo")
    Modulo.objects.get_or_create(
        slug=SLUG,
        defaults={
            "nome": "Cotações de Compras",
            "descricao": (
                "Cotação de vários produtos com vários fornecedores: propostas e revisões, "
                "custo real (frete, descontos, tributos, embalagem) e comparativo lado a lado. "
                "Requer o módulo Compras."
            ),
            "preco_mensal": 0,
            "ativo": True,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("registry", "0041_modulo_cnpjs_brasil"),
    ]

    operations = [
        # Desfazer não apaga: clientes podem já ter o módulo contratado.
        migrations.RunPython(criar, migrations.RunPython.noop),
    ]
