"""Cria o módulo Melhor Envio (etiquetas de frete no orçamento/venda) nos CPs já instalados.

O fixture initial_data.json só vale para instalações novas. Contratado à parte,
em Cliente.modulos_ativos; no ERP (>= 1.28.0) libera o bloco de etiquetas do
orçamento/venda e a lista Vendas > Envios. A cotação no carrinho do site não
depende do módulo, só da conexão Melhor Envio ativa.
"""

from django.db import migrations

SLUG = "melhor_envio"


def criar(apps, schema_editor):
    Modulo = apps.get_model("registry", "Modulo")
    Modulo.objects.get_or_create(
        slug=SLUG,
        defaults={
            "nome": "Melhor Envio",
            "descricao": (
                "Etiquetas de frete pelo Melhor Envio no orçamento e na venda: cotar, enviar ao carrinho, "
                "comprar com saldo, gerar, imprimir, rastrear e cancelar. A cotação no carrinho do site "
                "funciona só com a conexão ativa."
            ),
            "preco_mensal": 0,
            "ativo": True,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("registry", "0042_modulo_cotacoes"),
    ]

    operations = [
        # Desfazer não apaga: clientes podem já ter o módulo contratado.
        migrations.RunPython(criar, migrations.RunPython.noop),
    ]
