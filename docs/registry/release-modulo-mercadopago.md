# CP 1.9.0 — módulo Pagamentos online passa a ser Mercado Pago

- data: 2026-12-27
- tipo: MINOR (migration `registry/0046_modulo_mercadopago`)
- par com o ERP: 1.35.0, ordem livre. Para **ligar** o módulo num cliente, os dois precisam estar atualizados.

## O que muda

O módulo só atende o Mercado Pago, e cada instituição terá o seu. O código usado em `MODULOS_ATIVOS` passa de
`pagamentos` para `mercadopago`.

A migration cria `mercadopago` com o preço e a situação do antigo, leva os clientes e planos que o tinham e remove
`pagamentos`. Desfazer não traz o módulo antigo de volta. O `initial_data.json` já nasce com o nome novo.

## Implantação

1. Atualizar o CP para 1.9.0 (a migration roda sozinha).
2. Cliente que já tinha o módulo: atualizar o ERP para 1.35.0 e clicar em "Aplicar Configurações". Até lá, o
   Mercado Pago fica desligado no ERP dele; os dados não se perdem.
3. Trocar a URL do webhook no painel do Mercado Pago (ver `docs/infra/release-1.35.0.md` no ERP).
