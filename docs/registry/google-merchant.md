# Google Merchant no Control Plane

- módulo `google_merchant` no catálogo (migration `0048` + fixture), fora dos planos, com preço 0,00 a definir
- relay do retorno OAuth: `registry/google_merchant_oauth.py`, sobre `registry/oauth_relay.py` (o mesmo repasse do Arpa)
- credenciais do app da Arara: `registry/provisioning.py::credenciais_integracoes`
- testes: `registry/tests/test_google_merchant.py`
- lado ERP: `docs/modulos/google_merchant/` no repositório `erp`

## Relay

`https://ararasuite.com.br/integracoes/google-merchant/oauth/callback/` é a URL de retorno cadastrada no app OAuth do
Google Cloud. Ela lê `state=<cliente>.<nonce>` e responde 302 para `https://<subdomínio>/google-merchant/oauth/retorno/`
com `code`, `state`, `error` e `error_description`. As regras e respostas são as de `arpa-oauth-relay.md`. O CP não troca
o `code`; o ERP usa PKCE, então o `code` sozinho não serve para mais ninguém.

## Credenciais

`GOOGLE_MERCHANT_CLIENT_ID` e `GOOGLE_MERCHANT_CLIENT_SECRET` ficam no ambiente do CP (`web` e `celery`, ver
`stack-prod.yml`) e vão para o ERP só do cliente com o módulo contratado e com o par completo. O segredo nunca aparece em
tela nem em log. Trocar o segredo: atualizar o ambiente do CP e usar "Aplicar Configurações" em cada cliente com o módulo.

## Implantação

1. Publicar o CP antes do ERP: sem o relay no ar, a autorização do Google termina em 404.
2. Preencher as duas variáveis no ambiente do CP e reimplantar o stack dele.
3. Por cliente: marcar o módulo e "Aplicar Configurações".
