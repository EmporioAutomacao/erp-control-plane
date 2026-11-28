# Atualizar o SyncAgent/PDV pelo painel (CP 1.0.0)

## O que mudou

Antes, o CP só definia **quais** versões do SyncAgent/PDV uma loja podia escolher. A atualização dependia do dono da loja abrir **Atualizar App** no Tray.

Agora a aba **Versões** do Cliente pede a atualização por conta própria:

- **⇪ Atualizar** em cada linha da tabela de instalações e **⇪ Atualizar todas** ao lado de "🔄 Verificar versões agora".
- A tela de confirmação mostra as versões que o cliente pode usar, com a mais nova selecionada. São as mesmas do envio ao ERP: o catálogo ativo no modo automático ou a curadoria. Ficam de fora as versões cujo `erp_minimo` é maior que o ERP detectado.
- Há dois modos:
  - **Com confirmação** (`confirm`): o Tray avisa a loja, que instala agora ou agenda. Sem resposta, instala sozinho em 5 minutos.
  - **Imediata** (`auto`): instala no próximo heartbeat (cerca de 30 s), sem perguntar.
- A tabela também deixa as colunas centralizadas na vertical e mostra "inativa" num balão. O bloco da aba passa a ocupar a largura toda da página: o id `cp-versao-atual` e a regra `.readonly:has(#cp-versao-atual)` no `admin_custom.css` tiram o `max-w-2xl` que o Unfold põe nos campos somente leitura.
- A coluna **Atualização** mostra `⏳ <versão> · <modo>`. O tooltip traz a hora do pedido e a hora do aviso ou do agendamento na loja. O botão **✖ Cancelar** fica disponível até o agente reportar a versão nova.

## Como funciona

1. `registry/cp_atualizacao_agente.py::solicitar`:
   - Se `SincronizadorVersoes.ha_novidade()`, publica o pacote de versões antes (`agent-packages:sync`).
   - Depois faz `POST https://<host_publico>/v1/cp/agent-update:request` com `{cliente_id, version, confirmation_mode, instance_ids|null}` e Bearer `integracao_secret`.
2. No ERP, `sync_api/cp_update.py::CpAgentUpdateRequestAPIView`:
   - Exige que a versão seja um `SyncPackage.allowed`. `download_url`, `sha256` e notas vêm de lá, nunca do CP.
   - Confere `erp_minimo`.
   - Chama `services.request_installation_update`, a mesma função da ação "Solicitar atualização" do admin do ERP.
   - Instalação inativa ou já na versão (ou acima) volta em `skipped`.
3. O heartbeat entrega `pending_update` ao agente. O agente aplica conforme o modo e o ERP limpa o pedido quando o agente reporta a versão.
4. O `GET /v1/cp/status` passa a mandar `pending_update_*` por instalação. O `ColetorVersoes` grava esses dados em `InstalacaoAgente.atualizacao_pendente_*` (migration `0038`).
5. Para cancelar: `POST /v1/cp/agent-update:cancel`. Uma instalação já baixando a versão não é interrompida.

**Regras das telas:**
- Exigem `change_cliente` e o segredo de integração.
- São recusadas com migração de servidor ativa.
- Cada pedido e cada cancelamento vão para o histórico do Cliente (`log_change`).

**Erros mostrados ao operador:**
- ERP sem a rota (404): "atualize o ERP".
- `package_not_allowed`: "Sincronizar Versões".
- `erp_incompativel`, 401 e falha de conexão: mensagem em pt-BR.

## Ordem de implantação

1. **ERP** com `sync_api/cp_update.py` (rotas `/v1/cp/agent-update:request|cancel` e os campos `pending_update_*` no `/v1/cp/status`). É uma mudança aditiva: o CP antigo ignora os campos novos.
2. **CP** com a migration `0038`. Com um ERP antigo, os botões aparecem, mas o pedido volta com "atualize o ERP" e nada muda.

O SyncAgent não muda, porque o heartbeat já trata `pending_update` (modo `confirm` desde o pdv-local com `PendingUpdateConfirmationGate`). Agente antigo ignora `confirmation_mode` e instala na hora.

## Testes

- **CP:** `registry/tests/test_atualizacao_agente.py`.
- **ERP:** `sync_api.tests.CpAgentUpdateTests`.
