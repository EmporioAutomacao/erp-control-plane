# CP 1.11.0 — módulo Google Merchant

- data: 2027-01-01
- tipo: MINOR (migration `registry/0048_modulo_google_merchant`)
- par com o ERP: 1.49.0, **publicar o CP antes**. Sem o relay no ar, o login com o Google termina em 404.

## O que muda

- Módulo `google_merchant` no catálogo, fora dos planos. A migration o cria nos CPs instalados, sem mexer em quem já o tiver.
- Retorno do login do Google em `/integracoes/google-merchant/oauth/callback/`, com o mesmo repasse do Arpa
  (`registry/oauth_relay.py`). O retorno do Arpa continua igual.
- `GOOGLE_OAUTH_CLIENT_ID` e `GOOGLE_OAUTH_CLIENT_SECRET` no ambiente do CP vão só para o cliente com o módulo.

## Implantação

1. Atualizar o CP para 1.11.0 (a migration roda sozinha) e definir o preço mensal, que nasce em 0,00.
2. Para ligar num cliente: ERP dele em 1.49.0, módulo marcado no cadastro e "Aplicar Configurações". O módulo requer E-Commerce.
3. As duas variáveis podem ficar vazias até o app do Google ser verificado: o ERP oferece a conta de serviço. Quando
   existirem, preencher no stack do CP, reimplantar e repetir "Aplicar Configurações".

Ver `google-merchant.md`.
