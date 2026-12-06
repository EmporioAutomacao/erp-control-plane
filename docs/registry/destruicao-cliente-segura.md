# Destruição de cliente com trava de segurança

Destruir um cliente apaga o stack, os volumes (`pgdata`, `media`, `backups`), a pasta em
`CLIENTES_BASE_PATH/{slug}/` e o cadastro no CP. Não há como desfazer. Antes desta mudança bastava
um `confirm()` do navegador (ou a ação em lote, ou o "Excluir" padrão do Django) e nada era guardado:
os registros de backup iam junto, em cascata.

## Como funciona agora

1. **Quem pode:** superusuário ou usuário com a permissão `registry.destruir_cliente`
   ("Pode destruir cliente", em Usuários → Permissões). Os demais não veem a tela nem o arquivo.
2. **Confirmação** (`/admin/registry/cliente/<pk>/destruir/`, botão **Destruir…** na aba Status e Ações):
   - motivo (obrigatório, fica registrado);
   - o slug do cliente digitado;
   - a **senha do próprio usuário logado** (re-autenticação). 5 senhas erradas bloqueiam por 15 min
     (contador no cache do Django; com o `LocMemCache` padrão é por processo do gunicorn).
3. **Recusas** antes de mexer em qualquer coisa: migração de servidor ativa, outra destruição ativa,
   backup ou restauração em andamento, armazenamento não configurado.
4. **Backup final** (Celery, `task_destruicao_iniciar`): guarda as réplicas de web/cron, para os dois
   (o backup tem de ser o estado final) e dispara o backup no nó do cliente com
   `BackupCliente.origem='destruicao'`. O arquivo vai para `arquivados/<slug>/<id do cliente>/` no
   bucket, fora de `clientes/<slug>/`, que a retenção dos 3 automáticos poda.
5. **Conferência** (`task_destruicao_backup_terminado`): o backup precisa estar `concluido`, no bucket
   (`s3://`), com SHA-256 e **com o dump do banco** (aviso de `pg_dump` falho ou `{slug}_db` ausente
   reprova). Reprovado → o ERP volta às réplicas de antes, o pedido fica em **Falhou (cliente mantido)**.
6. **Destruição** (`MotorProvisionamento.destruir()`), só depois da conferência. O pedido fica em
   **Concluída (backup arquivado)** com `arquivado_ate` = conclusão + 90 dias.

Cliente **nunca ativado** (`aguardando_provisao`/`erro_provisao` sem `data_ativacao`) não tem banco nem
arquivos: é destruído sem backup (e sem exigir armazenamento), mas o pedido é registrado igual.

Durante o backup final o cadastro do cliente fica somente leitura, as operações de stack (backup,
restaurar, re-provisionar, aplicar, migrar) são recusadas e `task_suspender/reativar/atualizar_versao`
se reagendam — senão um "reativar" religaria o ERP no meio do backup.

## Clientes destruídos (Clientes → Clientes destruídos)

`DestruicaoCliente` sobrevive ao cliente: guarda nome, CNPJ, e-mail, plano, região, versão do ERP,
ID do cliente no CP, quem pediu, quando, o motivo, o log e o caminho/tamanho/SHA-256 do backup final.

- **⬇ Baixar:** link temporário (presigned) do backup final.
- **⏹ Cancelar a destruição:** só durante o backup final (ex.: worker do nó fora do ar e a tarefa
  parada na fila). Religa o ERP e mantém o cliente; um fim de backup que chegue depois é ignorado.
- **Apagar:** só superusuário, um de cada vez, e só **depois** de `arquivado_ate`. Leva o objeto do
  bucket junto. Pedidos que falharam ou foram cancelados não podem ser apagados (histórico).
  Nada é apagado automaticamente: o prazo é um mínimo.

### Restaurar um cliente destruído

Baixe o backup final, crie o cliente de novo (mesmo slug) e use **⬆ Importar Backup** + **↩ Restaurar**
na aba Backups. O `.tar.gz` tem `db.sql`, `media/`, `backups/` e `config/` (o `.env` antigo, com as
senhas, para consulta).

## Fora do escopo / limites conhecidos

- Os volumes são removidos com `docker volume rm` no manager (comportamento anterior do `destruir()`):
  num cliente cujo stack roda em outro nó, os volumes ficam nesse nó.
- Os backups automáticos/manuais do cliente em `clientes/<slug>/` continuam no bucket sem registro
  (como antes); o backup final é o que fica catalogado.
- Domínios no Cloudflare não são removidos (remova e clique em Aplicar Configurações antes).
- A trava de 90 dias é do CP. Para proteger também contra quem tem acesso direto ao bucket, configure
  retenção/Object Lock no prefixo `arquivados/` no RustFS.

## Código e testes

- `registry/destruicao.py` — regras, etapas e arquivo.
- `registry/tasks.py` — `task_destruicao_iniciar`, `task_destruicao_backup_terminado`,
  `task_destruicao_executar`; `destruicao_id` em `task_iniciar_backup_cliente`/`task_backup_cliente`.
- `registry/admin.py` — `ClienteAdmin._view_destruir` (tela), `DestruicaoClienteAdmin`;
  `ClienteAdmin.has_delete_permission = False`; ação em lote removida.
- Migration `0040_destruicao_cliente` (modelo, permissão, origem `destruicao`).
- `registry/tests/test_destruicao.py` (regras e etapas) e `registry/tests/test_destruicao_playwright.py`
  (telas no navegador: senha errada, pedido, cancelar, arquivo, staff sem permissão).
- Release: `docs/registry/release-destruicao-segura-e-host-novos-clientes.md` (1.2.0).
