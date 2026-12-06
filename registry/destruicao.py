"""Destruição de cliente com trava de segurança.

Destruir apaga o stack, os volumes, a pasta do cliente e o registro no CP: não há volta. Por isso:

1. Só quem é superusuário ou tem `registry.destruir_cliente` pode pedir, redigitando a própria
   senha, o slug do cliente e um motivo (`admin._view_destruir`).
2. O ERP do cliente é parado (web e cron) e um **backup final** é feito para `arquivados/<slug>/<id>/`
   no bucket (`BackupCliente.origem='destruicao'`, fora da retenção dos 3 automáticos).
3. Só com o backup concluído, enviado ao bucket, com SHA-256 e com o dump do banco a destruição
   acontece. Qualquer falha devolve o ERP às réplicas de antes e mantém o cliente.
4. `DestruicaoCliente` sobrevive ao cliente (dados de identificação + caminho do arquivo) e não pode
   ser apagado antes de `arquivado_ate` (conclusão + 90 dias). Apagar depois disso leva o objeto do
   bucket junto; nada é apagado sozinho.

Cliente que nunca foi ativado (aguardando/erro de provisionamento sem `data_ativacao`) não tem banco
nem arquivos: é destruído sem backup, mas o pedido fica registrado do mesmo jeito.

Doc: docs/registry/destruicao-cliente-segura.md
"""
import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

PERMISSAO = 'registry.destruir_cliente'
PREFIXO_ARQUIVO = 'arquivados'
TENTATIVAS_SENHA = 5
JANELA_TENTATIVAS_S = 15 * 60


class Recusa(Exception):
    """Pedido recusado antes de mexer em qualquer coisa."""


def _modelo():
    from .models import DestruicaoCliente
    return DestruicaoCliente


def log(destruicao_id, texto):
    from .log_operacao import LogOperacao
    LogOperacao(destruicao_id, modelo=_modelo()).linha(texto)


def pode_destruir(user):
    return bool(user and user.is_active and (user.is_superuser or user.has_perm(PERMISSAO)))


def precisa_backup(cliente):
    """Cliente nunca ativado não tem banco nem arquivos para guardar."""
    return not (cliente.data_ativacao is None and cliente.status in ('aguardando_provisao', 'erro_provisao'))


def destruicao_ativa(cliente):
    D = _modelo()
    return D.objects.filter(cliente=cliente, status__in=D.STATUS_ATIVOS).first()


def chave_arquivo(cliente, nome_arquivo):
    """Chave do backup final no bucket: fora de `clientes/<slug>/`, que a retenção poda."""
    return f'{PREFIXO_ARQUIVO}/{cliente.slug}/{cliente.pk}/{nome_arquivo}'


# ── Senha: re-autenticação com limite de tentativas ─────────────────────────

def _chave_tentativas(user):
    return f'destruir-cliente:tentativas:{user.pk}'


def senha_bloqueada(user):
    from django.core.cache import cache
    return cache.get(_chave_tentativas(user), 0) >= TENTATIVAS_SENHA


def conferir_senha(user, senha):
    """True se a senha é a do usuário logado. Erros contam para o bloqueio temporário."""
    from django.core.cache import cache
    chave = _chave_tentativas(user)
    if user.check_password(senha or ''):
        cache.delete(chave)
        return True
    try:
        cache.incr(chave)
    except ValueError:
        cache.set(chave, 1, JANELA_TENTATIVAS_S)
    logger.warning('Destruir cliente: senha incorreta para o usuario %s', user.get_username())
    return False


# ── Pedido ───────────────────────────────────────────────────────────────────

def recusas(cliente):
    """Motivos para não aceitar o pedido agora (lista vazia = pode)."""
    from .models import BackupCliente, MigracaoCliente
    motivos = []
    if MigracaoCliente.objects.filter(cliente=cliente).exclude(status__in=MigracaoCliente.STATUS_FINAIS).exists():
        motivos.append('O cliente está em migração de servidor: aguarde ela terminar.')
    if destruicao_ativa(cliente):
        motivos.append('Já existe uma destruição em andamento para este cliente.')
    if BackupCliente.objects.filter(cliente=cliente, status='em_andamento').exists():
        motivos.append('Há um backup em andamento: aguarde ele terminar.')
    if BackupCliente.objects.filter(cliente=cliente, restaurando=True).exists():
        motivos.append('Há uma restauração em andamento: aguarde ela terminar.')
    if precisa_backup(cliente):
        from . import storage_backup
        if not storage_backup.configurado():
            motivos.append(f'Sem armazenamento não há backup final. {storage_backup.MSG_NAO_CONFIGURADO}')
    return motivos


def solicitar(cliente, user, motivo):
    """Registra o pedido e dispara o backup final (ou a destruição, se não há o que guardar).

    Não confere senha nem permissão: isso é da view, antes de chamar."""
    from .models import BackupCliente
    if not pode_destruir(user):
        raise Recusa('Você não tem permissão para destruir clientes.')
    motivo = (motivo or '').strip()
    if not motivo:
        raise Recusa('Informe o motivo da destruição.')
    problemas = recusas(cliente)
    if problemas:
        raise Recusa(' '.join(problemas))

    from .tasks import task_destruicao_executar, task_destruicao_iniciar
    com_backup = precisa_backup(cliente)
    with transaction.atomic():
        d = _modelo().objects.create(
            cliente=cliente, cliente_uuid=cliente.pk, slug=cliente.slug, nome=cliente.nome,
            cnpj=cliente.cnpj or '', email_contato=cliente.email_contato or '',
            plano=str(cliente.plano) if cliente.plano_id else '',
            regiao=cliente.host.regiao_id if cliente.host_id else '',
            versao_erp=cliente.versao_erp_detectada or cliente.versao_erp or '',
            motivo=motivo, solicitada_por=user, solicitada_por_nome=user.get_username(),
            status='backup' if com_backup else 'destruindo', sem_backup=not com_backup,
        )
        if com_backup:
            backup = BackupCliente.objects.create(cliente=cliente, origem='destruicao', status='em_andamento')
            _modelo().objects.filter(pk=d.pk).update(backup=backup)
            transaction.on_commit(lambda: task_destruicao_iniciar.delay(d.pk))
        else:
            transaction.on_commit(lambda: task_destruicao_executar.delay(d.pk))
    log(d.pk, f'Destruição pedida por {user.get_username()}. Motivo: {motivo}')
    if not com_backup:
        log(d.pk, 'Cliente nunca ativado: não há banco nem arquivos para guardar; destruindo sem backup.')
    logger.warning('Destruicao do cliente %s pedida por %s', cliente.slug, user.get_username())
    return d


# ── Etapas (Celery, no manager) ──────────────────────────────────────────────

def iniciar(destruicao_id):
    """Para o ERP (o backup tem de ser o estado final) e despacha o backup ao nó do cliente."""
    from .tasks import _parar_app, _religar_app, _replicas_app, task_iniciar_backup_cliente
    d = _modelo().objects.select_related('cliente').get(pk=destruicao_id)
    if d.status != 'backup' or d.cliente is None or d.backup_id is None:
        return
    slug = d.cliente.slug
    replicas = None
    try:
        replicas = _replicas_app(slug)
        _modelo().objects.filter(pk=d.pk).update(replicas_app=replicas)
        log(d.pk, f'Réplicas atuais: web={replicas["web"]}, cron={replicas["cron"]}. Parando o ERP…')
        _parar_app(slug)
        log(d.pk, 'ERP parado. Fazendo o backup final (acompanhe também na aba Backups do cliente)…')
        task_iniciar_backup_cliente.delay(str(d.cliente_id), d.backup_id, destruicao_id=d.pk)
    except Exception as exc:
        if replicas is not None:
            _religar_app(slug, replicas)
        falhar(d.pk, f'Não foi possível iniciar o backup final: {exc}')
        raise


def avaliar_backup(backup, slug):
    """Motivo para não destruir com este backup, ou '' se ele serve."""
    from . import storage_backup
    if backup is None:
        return 'O registro do backup final sumiu.'
    if backup.status != 'concluido':
        return f'O backup final não terminou ({backup.get_status_display()}): {backup.mensagem or "sem detalhe"}'
    if not storage_backup.eh_remoto(backup.arquivo_path):
        return f'O backup final não está no armazenamento ({backup.arquivo_path or "sem arquivo"}).'
    if not backup.sha256:
        return 'O backup final não tem SHA-256.'
    avisos = backup.mensagem or ''
    if 'pg_dump falhou' in avisos or f'{slug}_db nao encontrado' in avisos:
        return f'O backup final não tem o banco de dados: {avisos}'
    return ''


def backup_terminado(destruicao_id):
    """Chamada ao fim do backup final: confere e destrói, ou religa o ERP e desiste."""
    from .models import BackupCliente
    D = _modelo()
    d = D.objects.select_related('cliente').filter(pk=destruicao_id).first()
    if d is None or d.status != 'backup' or d.cliente is None:
        return  # cancelada ou já tratada
    backup = BackupCliente.objects.filter(pk=d.backup_id).first()
    problema = avaliar_backup(backup, d.cliente.slug)
    if problema:
        if d.replicas_app is not None:
            from .tasks import _religar_app
            _religar_app(d.cliente.slug, d.replicas_app)
        falhar(d.pk, f'{problema} O ERP foi religado e o cliente NÃO foi destruído.', so_de='backup')
        return
    reivindicado = D.objects.filter(pk=d.pk, status='backup').update(
        status='destruindo', arquivo_path=backup.arquivo_path, tamanho_bytes=backup.tamanho_bytes,
        sha256=backup.sha256, avisos_backup=backup.mensagem or '', versao_erp=backup.versao_erp or d.versao_erp,
    )
    if not reivindicado:
        return  # cancelada entre a leitura e aqui
    from .log_operacao import fmt_bytes
    log(d.pk, f'Backup final conferido: {backup.arquivo_path} ({fmt_bytes(backup.tamanho_bytes)}, '
              f'SHA-256 {backup.sha256[:16]}…).'
              + (f' Avisos: {backup.mensagem}' if backup.mensagem else ''))
    executar(d.pk)


def executar(destruicao_id):
    """Destrói de fato. Só roda com o pedido em `destruindo` (backup conferido ou cliente sem dados)."""
    from .provisioning import MotorProvisionamento
    D = _modelo()
    d = D.objects.select_related('cliente').filter(pk=destruicao_id).first()
    if d is None or d.status != 'destruindo':
        return
    if d.cliente is None:
        falhar(d.pk, 'O cliente não existe mais no CP.', so_de='destruindo')
        return
    log(d.pk, f'Removendo o stack, os volumes e a pasta de "{d.slug}"…')
    try:
        MotorProvisionamento(d.cliente).destruir()
    except Exception as exc:
        falhar(d.pk, f'Falha ao destruir: {exc}. Confira o stack e os volumes à mão.', so_de='destruindo')
        raise
    agora = timezone.now()
    D.objects.filter(pk=d.pk).update(
        status='concluida', concluida_em=agora,
        arquivado_ate=timezone.localdate(agora) + timedelta(days=D.DIAS_ARQUIVO),
    )
    log(d.pk, 'CONCLUÍDA. ' + ('Sem backup (cliente nunca ativado).' if d.sem_backup else
                               f'Backup final arquivado por {D.DIAS_ARQUIVO} dias: {d.arquivo_path}'))
    logger.warning('Cliente %s destruido (pedido %s)', d.slug, d.pk)


def falhar(destruicao_id, mensagem, so_de=None):
    qs = _modelo().objects.filter(pk=destruicao_id)
    if so_de:
        qs = qs.filter(status=so_de)
    if qs.update(status='erro', mensagem=mensagem):
        log(destruicao_id, f'ERRO: {mensagem}')
        logger.error('Destruicao %s falhou: %s', destruicao_id, mensagem)


def cancelar(destruicao, user):
    """Desiste durante o backup final (ex.: worker do nó fora do ar): religa o ERP e mantém o cliente."""
    from .models import BackupCliente
    from .tasks import _religar_app
    if not _modelo().objects.filter(pk=destruicao.pk, status='backup').update(
        status='cancelada', mensagem=f'Cancelada por {user.get_username()}.',
    ):
        raise Recusa('Só dá para cancelar enquanto o backup final está em andamento.')
    if destruicao.backup_id:
        BackupCliente.objects.filter(pk=destruicao.backup_id, status='em_andamento').update(
            status='erro', progresso=100, mensagem='Destruição cancelada durante o backup final.',
        )
    destruicao.refresh_from_db(fields=['replicas_app'])
    if destruicao.cliente_id and destruicao.replicas_app is not None:
        _religar_app(destruicao.slug, destruicao.replicas_app)
    log(destruicao.pk, f'CANCELADA por {user.get_username()}. ERP religado; o cliente foi mantido.')


# ── Arquivo ─────────────────────────────────────────────────────────────────

def pode_apagar_arquivo(destruicao, hoje=None):
    """O arquivo só sai depois do prazo; pedidos que não destruíram nada ficam como histórico."""
    if destruicao.status != 'concluida' or destruicao.arquivado_ate is None:
        return False
    return (hoje or timezone.localdate()) > destruicao.arquivado_ate


def apagar_arquivo(destruicao):
    """Apaga o backup final do bucket e o registro. Recusa antes do prazo."""
    from . import storage_backup
    if not pode_apagar_arquivo(destruicao):
        raise Recusa(f'O arquivo de "{destruicao.slug}" só pode ser apagado depois de '
                     f'{destruicao.arquivado_ate:%d/%m/%Y}.' if destruicao.arquivado_ate else
                     'Este registro não pode ser apagado.')
    if storage_backup.eh_remoto(destruicao.arquivo_path):
        storage_backup.apagar(destruicao.arquivo_path)
    logger.warning('Arquivo da destruicao de %s apagado (%s)', destruicao.slug, destruicao.arquivo_path)
    destruicao.delete()
