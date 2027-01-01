"""Cria o módulo Google Merchant nos CPs já instalados (o fixture initial_data.json só vale para instalações novas).

Contratado à parte, em Cliente.modulos_ativos; no ERP é o app `google_merchant`.
"""

from django.db import migrations

SLUG = "google_merchant"


def criar(apps, schema_editor):
    Modulo = apps.get_model("registry", "Modulo")
    Modulo.objects.get_or_create(
        slug=SLUG,
        defaults={
            "nome": "Google Merchant",
            "descricao": (
                "Publica os produtos do site no Google (Shopping e listagens gratuitas), com preço e estoque sempre "
                "iguais aos do site, motivos de reprovação e resultados."
            ),
            "preco_mensal": 0,
            "ativo": True,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("registry", "0047_modulo_cashback"),
    ]

    operations = [
        # Desfazer não apaga: clientes podem já ter o módulo contratado.
        migrations.RunPython(criar, migrations.RunPython.noop),
    ]
