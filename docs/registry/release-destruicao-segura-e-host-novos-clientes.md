# Release 1.2.0 — destruição de cliente com trava de segurança e host para clientes novos

- data: 2026-12-06
- versão do CP: `1.2.0` (MINOR: recursos novos, migrations aditivas `0039` e `0040`)
- ERP / SyncAgent: sem mudança

## 1. Destruir cliente com trava de segurança

Antes, um `confirm()` do navegador (ou a ação em lote, ou o "Excluir" do Django) destruía o cliente sem guardar
nada, e os registros de backup iam junto em cascata. Agora:

- **Quem pode:** superusuário ou usuário com a permissão **Pode destruir cliente** (`registry.destruir_cliente`).
- **Confirmação** (botão **Destruir…**, aba Status e Ações): motivo, slug digitado e a **senha do próprio
  usuário**. 5 senhas erradas bloqueiam por 15 min.
- **Backup final obrigatório:** o ERP (web e cron) é parado, o backup vai para `arquivados/<slug>/<id>/` no
  bucket (fora da retenção dos 3 automáticos) e só depois de conferido (concluído, no bucket, SHA-256, com o
  banco) o cliente é destruído. Backup reprovado → ERP religado, cliente mantido.
- **Clientes → Clientes destruídos:** acompanhar ao vivo, cancelar durante o backup, baixar o backup final.
  O registro e o arquivo só podem ser apagados por superusuário **depois de 90 dias**.
- Cliente nunca ativado é destruído sem backup (não tem banco), mas o pedido fica registrado.
- Removidos: ação em lote "Destruir" e o "Excluir" padrão do Django no Cliente.

Detalhes, limites conhecidos e como restaurar: `docs/registry/destruicao-cliente-segura.md`.

## 2. Hosts que recebem clientes novos

Campo **Recebe clientes novos** no Host de Infraestrutura (migration `0039`). O cadastro pelo site e o valor
inicial do campo Host em Clientes → Adicionar usam `hosts.host_para_novo_cliente()`: entre os hosts ativos
marcados, o com menos clientes (cancelados não contam); Offline só se todos os marcados estiverem Offline.
Sem nenhum host marcado, nada muda (primeiro host ativo).

## Implantação

1. Atualizar o CP para `1.2.0` (Verificar Atualizações ou redeploy com Re-pull image) e ajustar
   `CP_VERSION=1.2.0` no stack do Portainer (dispensável se o `web` roda em `latest`).
2. As migrations rodam no boot. Nenhuma ação manual obrigatória.
3. Opcional: dar a permissão **Pode destruir cliente** a quem não é superusuário; marcar **Recebe clientes
   novos** nos hosts que devem receber cadastros.
4. Recomendado: retenção/Object Lock no prefixo `arquivados/` do RustFS (a trava de 90 dias é do CP).

## Testes

`registry/tests/test_destruicao.py`, `registry/tests/test_destruicao_playwright.py`,
`registry/tests/test_host_novo_cliente.py`, `landing/tests.py`. Suíte completa: 647 testes OK (1 pulado).
