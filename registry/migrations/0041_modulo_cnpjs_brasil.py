"""Cria o módulo CNPJs Brasil (add-on do Marketing) nos CPs já instalados.

O fixture initial_data.json só vale para instalações novas. Fica fora dos
planos: é contratado à parte, em Cliente.modulos_ativos.
"""

from django.db import migrations

SLUG = "cnpjs_brasil"


def criar(apps, schema_editor):
    Modulo = apps.get_model("registry", "Modulo")
    Modulo.objects.get_or_create(
        slug=SLUG,
        defaults={
            "nome": "CNPJs Brasil",
            "descricao": (
                "Pesquisa empresas na base da Receita Federal (CNPJs Brasil) e importa como leads "
                "do Marketing. Requer o módulo Marketing."
            ),
            "preco_mensal": 0,
            "ativo": True,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("registry", "0040_destruicao_cliente"),
    ]

    operations = [
        # Desfazer não apaga: clientes podem já ter o módulo contratado.
        migrations.RunPython(criar, migrations.RunPython.noop),
    ]
