"""
Relay do callback OAuth da API de Integracao do Arpa (Arpa Salesforce).

O portal do desenvolvedor do Arpa aceita **um unico** `redirect_uri` por
aplicativo e exige que ele seja identico em toda autorizacao. Cada cliente da
plataforma tem o ERP num endereco proprio (`<slug>.ararasuite.com.br`), entao o
`redirect_uri` cadastrado no Arpa aponta para o CP, que so repassa:

    Arpa --302--> https://<CP>/integracoes/arpa/oauth/callback/?code=...&state=<cliente>.<nonce>
    CP   --302--> https://<subdominio do cliente>/arpa/oauth/retorno/?code=...&state=...

`<cliente>` e o `CP_CLIENTE_ID` (UUID do `Cliente`, que o ERP ja recebe por
env no provisionamento) ou o slug do cliente.

Quem troca o `code` pelo token e o ERP do cliente (envia este mesmo
`redirect_uri` no POST /oauth/token e confere o nonce que guardou na sessao).
O CP nao conhece `client_secret` nem tokens e nao grava/loga o `code`.

Seguranca:
- o destino e sempre `site_url_cliente()` de um `Cliente` cadastrado e ativo,
  achado pelo slug do `state` -- nunca uma URL vinda da querystring (sem open
  redirect);
- `state` fora do formato `<cliente>.<nonce>` ou slug desconhecido/inativo -> pagina
  de erro, sem redirecionar.

Plano do lado ERP: docs/modulos/arpa/escopo-v1.md (decisao D5) no repo `erp`.
"""

from django.views.decorators.http import require_GET

from .oauth_relay import repassar_retorno

# Rota do ERP que recebe o repasse (app `arpa_pedidos`, repo `erp`).
ERP_RETORNO_PATH = '/arpa/oauth/retorno/'


@require_GET
def arpa_oauth_callback(request):
    return repassar_retorno(
        request, caminho_erp=ERP_RETORNO_PATH, provedor='Arpa', template_erro='registry/arpa_oauth_erro.html',
    )
