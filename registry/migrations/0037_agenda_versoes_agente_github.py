from django.db import migrations

NOME = 'Novas versões do SyncAgent (GitHub)'
TASK = 'registry.tasks.task_verificar_versoes_agente_github'


def agendar(apps, schema_editor):
    """Cria só se não existir tarefa para a mesma task (mesmo desativada de propósito: não reativa)."""
    IntervalSchedule = apps.get_model('django_celery_beat', 'IntervalSchedule')
    PeriodicTask = apps.get_model('django_celery_beat', 'PeriodicTask')
    if PeriodicTask.objects.filter(task=TASK).exists() or PeriodicTask.objects.filter(name=NOME).exists():
        return
    # IntervalSchedule não tem unicidade: um "30 minutos" duplicado criado no admin faria get_or_create
    # levantar MultipleObjectsReturned e travar o deploy do CP.
    intervalo = (
        IntervalSchedule.objects.filter(every=30, period='minutes').order_by('pk').first()
        or IntervalSchedule.objects.create(every=30, period='minutes')
    )
    PeriodicTask.objects.create(name=NOME, task=TASK, interval=intervalo, enabled=True)
    # Modelos históricos não disparam o signal que avisa o beat: marca a mudança à mão.
    from django.utils import timezone
    apps.get_model('django_celery_beat', 'PeriodicTasks').objects.update_or_create(
        ident=1, defaults={'last_update': timezone.now()},
    )


def desagendar(apps, schema_editor):
    removidas, _ = apps.get_model('django_celery_beat', 'PeriodicTask').objects.filter(name=NOME, task=TASK).delete()
    if removidas:
        from django.utils import timezone
        apps.get_model('django_celery_beat', 'PeriodicTasks').objects.update_or_create(
            ident=1, defaults={'last_update': timezone.now()},
        )


class Migration(migrations.Migration):

    dependencies = [
        ('registry', '0036_cliente_disco'),
        ('django_celery_beat', '0019_alter_periodictasks_options'),
    ]

    operations = [
        migrations.RunPython(agendar, desagendar),
    ]
