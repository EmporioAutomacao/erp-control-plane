"""
Relay do callback OAuth do Google Merchant Center.

O app OAuth da Arara no Google Cloud e um so e verificado pelo Google; o
`redirect_uri` cadastrado nele aponta para o CP, que repassa ao ERP do cliente:

    Google --302--> https://<CP>/integracoes/google-merchant/oauth/callback/?code=...&state=<cliente>.<nonce>
    CP     --302--> https://<subdominio do cliente>/google-merchant/oauth/retorno/?code=...&state=...

Regras do repasse em `oauth_relay.py`. Quem troca o `code` e o ERP do cliente, com PKCE: o `code` sozinho
nao serve para mais ninguem. Lado ERP: docs/modulos/google_merchant/ no repo `erp`.
"""

from django.views.decorators.http import require_GET

from .oauth_relay import repassar_retorno

# Rota do ERP que recebe o repasse (app `google_merchant`, repo `erp`).
ERP_RETORNO_PATH = '/google-merchant/oauth/retorno/'


@require_GET
def google_merchant_oauth_callback(request):
    return repassar_retorno(
        request, caminho_erp=ERP_RETORNO_PATH, provedor='Google',
        template_erro='registry/google_merchant_oauth_erro.html',
    )
