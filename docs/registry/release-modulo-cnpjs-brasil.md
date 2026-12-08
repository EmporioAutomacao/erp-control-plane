# Release 1.3.0 — módulo CNPJs Brasil no catálogo

- data: 2026-12-08
- tipo: MINOR (item novo no catálogo, migration de dados aditiva)
- par no ERP: `1.15.0` (tela Marketing > CNPJs Brasil)

## O que muda
- `registry.Modulo` `cnpjs_brasil` ("CNPJs Brasil"): pesquisa empresas na base da Receita Federal mantida pela
  AraraSuite e importa como leads do Marketing. Requer o módulo `marketing`.
- Criado pela migration `registry/0041_modulo_cnpjs_brasil` (`get_or_create`, desfazer não apaga) nos CPs já
  instalados e pelo `registry/fixtures/initial_data.json` nas instalações novas.
- Não entra em nenhum plano: é contratado à parte, nos módulos do cliente. O "Sincronizar Plano" leva o módulo ao
  ERP (`/v1/cp/plano:sync`).

## Implantação
- Ordem livre com o ERP. Liberar `cnpjs_brasil` para um cliente com ERP abaixo de `1.15.0` não tem efeito; basta
  atualizar a versão do cliente. No ERP, a tela só aparece com `marketing` e `cnpjs_brasil` ativos.
- Depois de liberar: criar o usuário do cliente no CNPJs Brasil (grupo Comercial), gerar o token e configurar a
  conexão no ERP (Configurações > Conexões > CNPJs Brasil). Ver `docs/modulos/marketing/cnpjs-brasil.md` no ERP.

## Testes
- `manage.py check` e `makemigrations --check` OK. A suíte `registry` não rodou nesta máquina: o banco local do CP
  não estava no ar (porta 5433 ocupada pelo Postgres do CNPJs Brasil).
