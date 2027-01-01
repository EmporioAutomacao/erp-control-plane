"""
Repasse do retorno OAuth de um provedor externo ao ERP do cliente.

Comum aos provedores que exigem um unico `redirect_uri` por aplicativo (Arpa, Google). O CP so repassa
`code`/`state`: nao troca o codigo, nao conhece tokens e nao grava nem loga o `code`.

- o destino e sempre `site_url_cliente()` de um `Cliente` cadastrado e ativo, achado pelo `state`
  (`<cliente>.<nonce>`) -- nunca uma URL vinda da querystring (sem open redirect);
- o caminho no ERP e fixo por provedor;
- parametro fora de `PARAMS_REPASSADOS` e descartado.
"""

import re
import uuid
from urllib.parse import urlencode

from django.http import HttpResponseRedirect
from django.shortcuts import render

from .models import Cliente
from .provisioning import site_url_cliente

# Status em que a instancia do ERP esta no ar para receber o retorno.
STATUS_ACEITOS = ('ativo', 'trial', 'atualizando')

# <cliente>.<nonce>: cliente = UUID (CP_CLIENTE_ID) ou slug no formato do
# SlugField; nonce url-safe (secrets.token_urlsafe).
STATE_RE = re.compile(r'^(?P<cliente>[-a-zA-Z0-9_]{1,50})\.(?P<nonce>[A-Za-z0-9_-]{8,128})$')

# `error`/`error_description` cobrem o usuario clicar em "Cancelar" na tela de
# autorizacao (padrao OAuth2).
PARAMS_REPASSADOS = ('code', 'state', 'error', 'error_description')
TAMANHO_MAXIMO_PARAMETRO = 2048


def _filtro_cliente(identificador):
    """UUID valido -> busca por id (o ERP so conhece o CP_CLIENTE_ID); senao, por slug."""
    try:
        return {'id': uuid.UUID(identificador)}
    except ValueError:
        return {'slug': identificador}


def repassar_retorno(request, *, caminho_erp, provedor, template_erro):
    def erro(mensagem, status):
        response = render(request, template_erro, {'mensagem': mensagem}, status=status)
        response['Cache-Control'] = 'no-store'
        response['Referrer-Policy'] = 'no-referrer'
        return response

    state = (request.GET.get('state') or '').strip()
    match = STATE_RE.match(state)
    if not match:
        return erro(f'O retorno do {provedor} veio sem identificacao valida do cliente.', 400)

    if not (request.GET.get('code') or '').strip() and not (request.GET.get('error') or '').strip():
        return erro(f'O retorno do {provedor} veio sem o codigo de autorizacao.', 400)

    cliente = Cliente.objects.filter(
        **_filtro_cliente(match.group('cliente')), status__in=STATUS_ACEITOS,
    ).only('slug', 'subdominio').first()
    if cliente is None:
        return erro('Cliente nao encontrado ou inativo na plataforma.', 404)

    params = {}
    for nome in PARAMS_REPASSADOS:
        valor = (request.GET.get(nome) or '').strip()
        if not valor:
            continue
        if len(valor) > TAMANHO_MAXIMO_PARAMETRO:
            return erro(f'O retorno do {provedor} veio com parametros invalidos.', 400)
        params[nome] = valor

    response = HttpResponseRedirect(f'{site_url_cliente(cliente)}{caminho_erp}?{urlencode(params)}')
    response['Cache-Control'] = 'no-store'
    response['Referrer-Policy'] = 'no-referrer'
    return response
