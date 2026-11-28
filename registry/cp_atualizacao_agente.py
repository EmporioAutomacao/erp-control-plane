"""
Pedido de atualização do SyncAgent/PDV de um cliente, a partir do CP.

O botão "⇪ Atualizar" (aba Versões do Cliente) chama o ERP do cliente em
POST /v1/cp/agent-update:request, que preenche SyncInstallation.pending_update_*
(o mesmo da ação "Solicitar atualização" do admin do ERP). O agente recebe o
pedido no próximo heartbeat (~30 s) e:
- modo `confirm`: avisa a loja no Tray (instalar agora/agendar; sem resposta,
  instala sozinho em 5 min);
- modo `auto`: instala na hora.

O ERP só aceita versão que o CP já publicou (SyncPackage.allowed) — por isso,
se a curadoria mudou desde o último envio, o pacote de versões é sincronizado
antes do pedido. download_url/sha256 saem do SyncPackage do ERP, nunca daqui.

Lado ERP: sync_api/cp_update.py (repo `erp`). Sem a rota (ERP antigo) = 404.
"""

import logging

from .cp_push import SincronizadorVersoes, _mensagem_erro_http_amigavel
from .versoes import _tupla, eh_semver

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 15

MODOS = {
    'confirm': 'com confirmação da loja',
    'auto': 'imediata',
}

_MOTIVOS_IGNORADA = {
    'not_found': 'não existe mais no ERP',
    'inactive': 'instalação inativa',
    'downgrade_or_same': 'já está nessa versão ou acima',
}


class Recusa(Exception):
    """Pedido não enviado ou recusado pelo ERP — a mensagem vai pro admin."""


def versoes_disponiveis(cliente):
    """Versões que o cliente pode receber, da mais nova para a mais antiga:
    as mesmas do push (catálogo ativo no modo automático, senão a curadoria),
    sem as que exigem ERP mais novo que o detectado."""
    versoes = [v for v in SincronizadorVersoes(cliente)._versoes_a_enviar() if eh_semver(v.versao)]
    erp = cliente.versao_erp_detectada
    if eh_semver(erp):
        versoes = [v for v in versoes
                   if not eh_semver(v.erp_minimo) or _tupla(erp) >= _tupla(v.erp_minimo)]
    return sorted(versoes, key=lambda v: _tupla(v.versao), reverse=True)


def ja_atualizada(instalacao, versao):
    """True se a instalação já está em `versao` ou acima (o ERP a ignoraria)."""
    atual = instalacao.agent_version
    return eh_semver(atual) and eh_semver(versao) and _tupla(atual) >= _tupla(versao)


def _post(cliente, rota, payload):
    import requests

    from . import http_publico

    url = f'https://{cliente.host_publico}/v1/cp/{rota}'
    try:
        resp = requests.post(
            url, json=payload, timeout=TIMEOUT_SECONDS,
            headers={
                'Authorization': f'Bearer {cliente.integracao_secret}',
                'User-Agent': http_publico.user_agent(),
            },
        )
    except requests.exceptions.Timeout:
        raise Recusa(f'O ERP não respondeu em {TIMEOUT_SECONDS}s (timeout).')
    except requests.exceptions.ConnectionError:
        raise Recusa(f'Não foi possível conectar em {cliente.host_publico} (host fora do ar ou DNS não resolve).')

    if resp.status_code == 404:
        raise Recusa('O ERP deste cliente ainda não aceita pedidos de atualização pelo painel '
                     '(rota /v1/cp/agent-update ausente): atualize o ERP e tente de novo.')
    if not resp.ok:
        try:
            corpo = resp.json() or {}
        except ValueError:
            corpo = {}
        erro = corpo.get('error', '')
        if erro == 'package_not_allowed':
            raise Recusa(f'O ERP não tem a versão {corpo.get("version", "")} liberada para este cliente. '
                         'Clique em "⇪ Sincronizar Versões com o ERP" e tente de novo.')
        if erro == 'erp_incompativel':
            raise Recusa(f'Essa versão exige ERP {corpo.get("erp_minimo", "?")} ou maior; '
                         f'o cliente está no {corpo.get("erp_version", "?")}.')
        raise Recusa(_mensagem_erro_http_amigavel(resp))
    try:
        return resp.json()
    except ValueError:
        raise Recusa(f'Resposta ilegível do ERP: {resp.text[:200]}')


def _exigir_segredo(cliente):
    if not cliente.integracao_secret:
        raise Recusa('Este cliente ainda não tem um segredo de integração. Clique em '
                     '"⚙ Aplicar Configurações" primeiro e tente de novo.')


def solicitar(cliente, versao, modo='confirm', instance_ids=None, iniciada_por=None):
    """Pede a atualização para `versao` nas instalações `instance_ids` (None = todas).

    Devolve (pedidas, ignoradas) — ignoradas = [(instalação, motivo pt-BR)].
    Levanta Recusa se nada foi pedido por um motivo que o operador precisa ver.
    """
    _exigir_segredo(cliente)
    if modo not in MODOS:
        raise Recusa('Modo de atualização inválido.')
    permitidas = {v.versao: v for v in versoes_disponiveis(cliente)}
    if versao not in permitidas:
        raise Recusa(f'A versão {versao} não está entre as versões que este cliente pode usar.')

    sinc = SincronizadorVersoes(cliente, iniciada_por=iniciada_por)
    if sinc.ha_novidade():
        registro = sinc.sincronizar()
        if registro.status != 'concluida':
            raise Recusa('Não foi possível publicar as versões no ERP antes do pedido: '
                         f'{registro.mensagem_erro or "veja o log da sincronização"}')

    corpo = _post(cliente, 'agent-update:request', {
        'cliente_id': str(cliente.id),
        'version': versao,
        'confirmation_mode': modo,
        'instance_ids': list(instance_ids) if instance_ids is not None else None,
    })
    rotulos = dict(cliente.instalacoes_agente.values_list('instance_id', 'installation_label'))
    ignoradas = [
        (rotulos.get(s.get('instance_id')) or s.get('instance_id', '?'),
         _MOTIVOS_IGNORADA.get(s.get('reason'), s.get('reason', '?')))
        for s in corpo.get('skipped') or []
    ]
    pedidas = int(corpo.get('requested') or 0)
    logger.info('Atualizacao do agente pedida: cliente=%s versao=%s modo=%s pedidas=%s',
                cliente.slug, versao, modo, pedidas)
    return pedidas, ignoradas


def cancelar(cliente, instance_ids=None):
    """Cancela o pedido pendente. Devolve quantas instalações tinham pedido."""
    _exigir_segredo(cliente)
    corpo = _post(cliente, 'agent-update:cancel', {
        'cliente_id': str(cliente.id),
        'instance_ids': list(instance_ids) if instance_ids is not None else None,
    })
    return int(corpo.get('cancelled') or 0)
