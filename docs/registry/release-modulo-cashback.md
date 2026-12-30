# CP 1.10.0 — módulo Cashback

- data: 2026-12-29
- tipo: MINOR (migration `registry/0047_modulo_cashback`)
- par com o ERP: 1.41.0, ordem livre. Para **ligar** o módulo num cliente, os dois precisam estar atualizados.

## O que muda

Módulo `cashback` no catálogo, fora dos planos. A migration o cria nos CPs instalados, sem mexer em quem já o tiver; o
`initial_data.json` cobre as instalações novas. Desfazer a migration não apaga o módulo.

## Implantação

1. Atualizar o CP para 1.10.0 (a migration roda sozinha) e definir o preço mensal, que nasce em 0,00.
2. Para ligar num cliente: ERP dele em 1.41.0, módulo marcado no cadastro e "Aplicar Configurações". O módulo requer Vendas.
3. O programa ainda nasce desligado no ERP; ver `docs/infra/release-1.41.0.md` no repositório do ERP.
