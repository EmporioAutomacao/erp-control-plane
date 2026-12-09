# Release 1.4.0 — módulo Cotações de Compras no catálogo

- data: 2026-12-09
- tipo: MINOR (item novo no catálogo, migration de dados aditiva)
- par no ERP: a versão que publicar o módulo Cotações (complemento de Compras)

## O que muda
- `registry.Modulo` `cotacoes` ("Cotações de Compras"): cotação de vários produtos com vários fornecedores,
  propostas e revisões, custo real (frete, descontos, tributos, embalagem) e comparativo lado a lado. Requer o
  módulo `compras`.
- Criado pela migration `registry/0042_modulo_cotacoes` (`get_or_create`, desfazer não apaga) nos CPs já
  instalados e pelo `registry/fixtures/initial_data.json` nas instalações novas.
- Não entra em nenhum plano: é contratado à parte, nos módulos do cliente. O "Sincronizar Plano" leva o módulo ao
  ERP (`/v1/cp/plano:sync`).

## Implantação
- Ordem livre com o ERP. Liberar `cotacoes` para um cliente com ERP sem o módulo não tem efeito; no ERP, a tela só
  aparece com `compras` e `cotacoes` ativos.
