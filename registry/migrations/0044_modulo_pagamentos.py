"""Cria o módulo Pagamentos online (Mercado Pago no site) nos CPs já instalados.

O fixture initial_data.json só vale para instalações novas. Contratado à parte,
em Cliente.modulos_ativos; no ERP (>= par da release do app pagamentos) libera
Conexões > Pagamentos online, o botão Pagar na Minha Conta do site e o pagamento
na finalização do carrinho. Com o módulo suspenso, pagamentos já iniciados
continuam sendo conferidos pelo ERP (webhook e conciliação).
"""

from django.db import migrations

SLUG = "pagamentos"


def criar(apps, schema_editor):
    Modulo = apps.get_model("registry", "Modulo")
    Modulo.objects.get_or_create(
        slug=SLUG,
        defaults={
            "nome": "Pagamentos online",
            "descricao": (
                "Pagamento do pedido do site pelo Mercado Pago (cartão, Pix e boleto), uma conta por empresa: "
                "aprovado vira venda com o título quitado no caixa."
            ),
            "preco_mensal": 0,
            "ativo": True,
        },
    )


class Migration(migrations.Migration):

    dependencies = [
        ("registry", "0043_modulo_melhor_envio"),
    ]

    operations = [
        # Desfazer não apaga: clientes podem já ter o módulo contratado.
        migrations.RunPython(criar, migrations.RunPython.noop),
    ]
