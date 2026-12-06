from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('registry', '0038_instalacaoagente_atualizacao_pendente'),
    ]

    operations = [
        migrations.AddField(
            model_name='hostinfraestrutura',
            name='recebe_novos_clientes',
            field=models.BooleanField(
                default=False,
                help_text='Clientes novos (cadastro do site e sugestão no admin) vão para o host marcado com menos '
                          'clientes. Sem nenhum marcado, vale o primeiro host ativo (região e nome em ordem alfabética).',
                verbose_name='Recebe clientes novos',
            ),
        ),
    ]
