# Changelog - Control Plane AraraSuite

Versionamento semantico `MAJOR.MINOR.PATCH`, igual ao contrato `sync` e ao SyncAgent:

- **MAJOR**: mudanca incompativel (acao manual na implantacao, algo removido/renomeado que cliente, CP ou
  SyncAgent usam, ou ordem obrigatoria de implantacao que quebra quem nao seguir).
- **MINOR**: recurso novo compativel (tela, campo, endpoint, migration aditiva). Recurso + correcao = MINOR.
- **PATCH**: so correcao.

Uma entrada por versao, a mais nova no topo: o que mudou em poucas linhas e a ordem de implantacao quando houver
par com o ERP ou o SyncAgent. O detalhe continua na doc de release de cada versao (`docs/registry/release-*.md`).

Ate `0.0.64` a versao so somava 1 no ultimo numero; o primeiro release no padrao novo e `1.0.0`.

## [1.11.0] - 2027-01-01
- Módulo **Google Merchant** no catálogo (migration `0048`, fora dos planos, preço 0,00 a definir), retorno do login do Google
  e credenciais do app da Arara (`GOOGLE_OAUTH_CLIENT_*`) enviadas só ao cliente com o módulo. Podem ficar vazias por enquanto.
- **Par com o ERP 1.49.0: publicar o CP antes.** Ver `docs/registry/release-modulo-google-merchant.md`.

## [1.10.2] - 2026-12-30
- "Re-provisionar" e o provisionamento também só deixam o cliente Ativo quando o `/health/` responde com a versão pedida.
  Sem resposta no prazo, a etapa `subir_stack` do log mostra Erro com o motivo (antes ficava em Executando).
- Sem migration e sem par com ERP ou SyncAgent. Ver `docs/registry/release-versao-erp-disponivel.md`.

## [1.10.1] - 2026-12-30
- "Atualizar versão" do cliente só fica Concluída quando o `/health/` responde com a versão nova (até 5 minutos). Antes,
  qualquer resposta 200 bastava, inclusive a da versão antiga. Sem resposta no prazo, o histórico registra Erro com o motivo.
- Sem migration e sem par com ERP ou SyncAgent. Ver `docs/registry/release-versao-erp-disponivel.md`.

## [1.10.0] - 2026-12-29
- Módulo `cashback` (Cashback) no catálogo, fora dos planos, com preço 0,00 a definir. Migration `0047`.
- Par com o ERP 1.41.0, ordem livre; para ligar o módulo os dois precisam estar atualizados. Ver
  `docs/registry/release-modulo-cashback.md`.

## [1.9.0] - 2026-12-27
- O módulo `pagamentos` (Pagamentos online) passa a ser `mercadopago` (Mercado Pago). A migration `0046` leva clientes,
  planos, preço e situação e remove o antigo.
- Par com o ERP 1.35.0, ordem livre; para ligar o módulo os dois precisam estar atualizados. Cliente que já o tinha precisa
  de "Aplicar Configurações". Ver `docs/registry/release-modulo-mercadopago.md`.

## [1.8.0] - 2026-12-19
- Módulo `frete_tabela` (Tabela de frete) no catálogo: frete próprio por faixa de CEP e peso no ERP. Migration `0045`.
- Módulo `pagamentos` (Pagamentos online, Mercado Pago no site) no catálogo: migration `0044`. O app do ERP ainda
  não saiu em release; ligar o módulo antes disso não muda nada no cliente.
- Par com o ERP 1.30.0 (`frete_tabela`), ordem livre. Ver `docs/registry/release-modulos-frete-tabela-pagamentos.md`.

## [1.7.0] - 2026-12-19
- Módulo `melhor_envio` (Melhor Envio) no catálogo: etiquetas de frete no orçamento/venda do ERP. Fica fora dos
  planos (contratado à parte). A migration `0043` só cria o módulo.
- Par com o ERP 1.28.0, ordem livre. Ver `docs/registry/release-modulo-melhor-envio.md`.

## [1.6.0] - 2026-12-11
- Botao junto da versao disponivel para solicitar a atualizacao do ERP do cliente, com confirmacao,
  verificacao da versao publicada e trava anti-downgrade. Somente o CP; sem migration.
  Ver `docs/registry/release-versao-erp-disponivel.md`.

## [1.5.1] - 2026-12-11
- Corrige a consulta da versao disponivel do ERP privado usando as credenciais Docker do servidor,
  com alternativa nas credenciais de Verificar Atualizacoes. Somente o CP; sem migration.
  Ver `docs/registry/release-versao-erp-disponivel.md`.

## [1.5.0] - 2026-12-11
- A linha do ERP no cadastro do cliente mostra a versao mais recente disponivel no Docker Hub,
  alem da versao em execucao e do alvo configurado. A consulta ocorre em segundo plano.
- **Ordem:** somente o CP, sem migration ou alteracao no ERP. Ver `docs/registry/release-versao-erp-disponivel.md`.

## [1.4.0] - 2026-12-09
- Modulo `cotacoes` (Cotacoes de Compras) no catalogo: cotacao de varios produtos com varios fornecedores,
  propostas, custo real e comparativo; requer `compras`, fora dos planos (contratado a parte). Migration `0042`
  (so cria o modulo).
- Par com o ERP que publicar o modulo Cotacoes, ordem livre. Ver `docs/registry/release-modulo-cotacoes.md`.

## [1.3.0] - 2026-12-08
- Modulo `cnpjs_brasil` (CNPJs Brasil) no catalogo: pesquisa a base da Receita e importa como leads do Marketing;
  requer `marketing`, fora dos planos (contratado a parte). Migration `0041` (so cria o modulo).
- Par com ERP `1.15.0`, ordem livre. Ver `docs/registry/release-modulo-cnpjs-brasil.md`.

## [1.2.0] - 2026-12-06
- Destruir cliente com trava de seguranca: tela de confirmacao com motivo, slug digitado e senha do proprio
  usuario (permissao `registry.destruir_cliente` ou superusuario; 5 senhas erradas bloqueiam 15 min). O ERP e
  parado e um backup final vai para `arquivados/<slug>/<id>/` no bucket; o cliente so e destruido se o backup
  estiver concluido, com SHA-256 e com o banco. Nova tela Clientes > Clientes destruidos (acompanhar, cancelar,
  baixar), arquivo guardado no minimo 90 dias (migration `0040`). Acao em lote e "Excluir" do Django removidos.
  Doc: `docs/registry/destruicao-cliente-segura.md`.
- Hosts ganham "Recebe clientes novos" (migration `0039`): cliente novo (landing e admin) vai para o host
  marcado com menos clientes; sem nenhum marcado, nada muda.
- **Ordem:** so o CP; migrations aditivas. Doc de release:
  `docs/registry/release-destruicao-segura-e-host-novos-clientes.md`.

## [1.1.1] - 2026-12-02
- Migracao entre servidores: a contagem de linhas do manifesto passa a ler o heap com varredura sequencial
  (indices desligados via `PGOPTIONS`), igual ao `pg_dump`. Indice corrompido na origem fazia o destino parecer
  "diferente" (caso `vendas_venda_corrompida_20261001` 87979 x 93656). Doc:
  `docs/registry/release-contagem-manifesto-sem-indice.md`.
- **Ordem:** so o CP; sem migration.

## [1.1.0] - 2026-12-01
- Catalogo de modulos ganha `frota` (Frota), criado no boot por `carregar_dados_iniciais`; nao entra em nenhum
  plano sozinho. Detalhe em `docs/registry/release-modulo-frota.md`.
- **Ordem:** CP antes ou junto do ERP `1.8.0`; liberar o modulo para ERP mais antigo nao tem efeito.

## [1.0.0] - 2026-11-28
- Primeiro release no versionamento semantico (`docs/registry/versionamento-semantico-releases.md`).
- Atualizar o SyncAgent/PDV pelo painel: na aba Versoes do Cliente, botao Atualizar por instalacao e
  Atualizar todas, com escolha da versao e do modo (com confirmacao da loja ou imediata), pedido pendente
  na tabela com Cancelar; bloco da aba ocupa a largura toda (migration `0038`, aditiva).
- **Ordem:** ERP com `/v1/cp/agent-update:request|cancel` antes; com ERP antigo o pedido volta com
  "atualize o ERP" e nada muda. SyncAgent sem mudanca.
- Doc: `docs/registry/release-atualizar-syncagent-pelo-cp.md`.

## [0.0.64] - 2026-11-25
- Verificacao automatica das versoes novas do SyncAgent no GitHub a cada 30 min (migration `0037`): so
  versoes maiores que a maior do catalogo; clientes automaticos recebem na hora.
- Signals enfileiram tasks so apos o commit; cadastro pela landing ja com os modulos do plano; botao do
  GitHub sem reativar versao aposentada nem regravar sem mudanca (POST com permissao); exclusao de versao
  bloqueada.
- Sem ordem de implantacao. Doc: `docs/registry/release-verificacao-automatica-versoes-syncagent.md`.

## [0.0.63] - 2026-11-24
- Servidor MCP do ERP por cliente (servico `<slug>_mcp`, ligado pelo modulo Agentes).
- Doc: `docs/registry/release-servico-mcp-clientes.md`.
