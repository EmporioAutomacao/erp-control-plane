"""O módulo Pagamentos online (pagamentos) passa a ser Mercado Pago (mercadopago).

O slug é a chave primária, então o módulo novo é criado com o preço e a situação
do antigo, recebe os clientes e planos dele e só depois o antigo é removido.
O ERP (>= 1.35.0) lê o slug em MODULOS_ATIVOS: cliente que já tinha o módulo
precisa de "Aplicar Configurações".
"""

from django.db import migrations

ANTIGO = "pagamentos"
NOVO = "mercadopago"


def renomear(apps, schema_editor):
    Modulo = apps.get_model("registry", "Modulo")
    Cliente = apps.get_model("registry", "Cliente")
    Plano = apps.get_model("registry", "Plano")
    antigo = Modulo.objects.filter(slug=ANTIGO).first()
    novo, _ = Modulo.objects.get_or_create(
        slug=NOVO,
        defaults={
            "nome": "Mercado Pago",
            "descricao": (
                "Pagamento do pedido do site pelo Mercado Pago (cartão, Pix e boleto), uma conta por empresa: "
                "aprovado vira venda com o título quitado no caixa."
            ),
            "preco_mensal": antigo.preco_mensal if antigo else 0,
            "ativo": antigo.ativo if antigo else True,
        },
    )
    if antigo is None:
        return
    for cliente in Cliente.objects.filter(modulos_ativos=antigo):
        cliente.modulos_ativos.add(novo)
    for plano in Plano.objects.filter(modulos_inclusos=antigo):
        plano.modulos_inclusos.add(novo)
    antigo.delete()


class Migration(migrations.Migration):

    dependencies = [
        ("registry", "0045_modulo_frete_tabela"),
    ]

    operations = [
        migrations.RunPython(renomear, migrations.RunPython.noop),
    ]
