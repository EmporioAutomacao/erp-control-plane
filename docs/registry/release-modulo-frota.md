# Release 1.1.0 — módulo Frota no catálogo

- data: 2026-12-01
- tipo: MINOR (item novo no catálogo, sem migration)
- par no ERP: `1.8.0` (app `frota`)

## O que muda
- `registry/fixtures/initial_data.json` ganha o `registry.modulo` `frota` ("Frota": veículos, motoristas,
  quilometragem, abastecimentos, manutenções, documentação, despesas, alertas e dashboard).
- O módulo é criado no boot por `carregar_dados_iniciais` (só cria o que falta, não mexe nos existentes).
- Não entra em nenhum plano automaticamente: para liberar a um cliente, incluir o módulo no plano dele (ou nos
  módulos do cliente) pelo admin. O "Sincronizar Plano" leva o módulo ao ERP (`/v1/cp/plano:sync`).

## Implantação
- CP antes do ERP ou junto. Liberar `frota` para um cliente com ERP abaixo de `1.8.0` não tem efeito
  (o ERP antigo não tem o app); basta atualizar a versão do cliente.
