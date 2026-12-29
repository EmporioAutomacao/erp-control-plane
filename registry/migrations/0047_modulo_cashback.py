"""Cria o módulo Cashback nos CPs já instalados (o fixture initial_data.json só vale para instalações novas).

Contratado à parte, em Cliente.modulos_ativos; no ERP é o app `cashback`.
"""

from django.db import migrations

SLUG = "cashback"


def criar(apps, schema_editor):
    Modulo = apps.get_model("registry", "Modulo")
    Modulo.objects.get_or_create(
        slug=SLUG,
        defaults={
            "nome": "Cashback",
            "descricao": (
                "Programa de recompra: o cliente ganha de volta parte do que pagou no site e nas vendas do ERP, "
                "com regras por produto, níveis, carência e validade."
            ),
            "preco_mensal": 0,
            "ativo": True,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("registry", "0046_modulo_mercadopago"),
    ]

    operations = [
        # Desfazer não apaga: clientes podem já ter o módulo contratado.
        migrations.RunPython(criar, migrations.RunPython.noop),
    ]
