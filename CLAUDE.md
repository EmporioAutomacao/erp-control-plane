# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Visão geral

Este repositório é o **painel de controle SaaS** da plataforma AraraSuite — ele **não é o ERP em si**, mas o sistema que gerencia os clientes (tenants) e provisiona instâncias isoladas do ERP em Docker Swarm para cada um. Todo o código, labels e verbose_names estão em **português brasileiro**.

## Comandos de desenvolvimento

**Pré-requisito:** Docker Desktop em execução.

```powershell
# 1. Subir banco e Redis (necessário antes do runserver)
docker compose -f docker-compose.dev.yml up -d db redis

# 2. Servidor de desenvolvimento (porta padrão 8000 ou escolha outra)
.\venv\Scripts\python.exe manage.py runserver 8001

# 3. Migrations
.\venv\Scripts\python.exe manage.py migrate

# 4. Carregar dados iniciais (planos e módulos) — só cria os ausentes, nunca sobrescreve
#    (NÃO usar loaddata: ele reverte preços/edições do admin; o entrypoint.sh roda este comando a cada boot)
.\venv\Scripts\python.exe manage.py carregar_dados_iniciais

# 5. Shell Django
.\venv\Scripts\python.exe manage.py shell

# 6. Worker Celery (em terminal separado, para dev local sem Docker)
# IMPORTANTE: no Windows usar --pool=solo (o prefork padrão falha com WinError 5/6)
.\venv\Scripts\python.exe -m celery -A core worker --loglevel=info --pool=solo

# 7. Rebuild da imagem dev do Celery (após mudanças em requirements.txt)
docker compose -f docker-compose.dev.yml build celery
docker compose -f docker-compose.dev.yml up -d celery
```

O banco PostgreSQL sobe na porta `5433` (mapeada de `5432` no container) e o Redis na `6380`. Configure no `.env` conforme `.env.example`.

**Variável crítica para dev local:** defina `PROVISIONING_CHECK_HTTP=false` no `.env` — sem isso, o provisionamento tenta acessar `{slug}.ararasuite.com.br` que não resolve localmente.

## Arquitetura

### Apps Django

- **`registry`** — núcleo do sistema. Modelos de negócio, lógica de provisionamento, tasks Celery, admin.
- **`landing`** — site público com formulário de cadastro que dispara o provisionamento.
- **`core`** — settings, URLs raiz (`core/urls.py`).

### Fluxo principal: cadastro → provisionamento → e-mail

```
POST /comecar/  →  view cadastro()
    └── transaction.atomic(): Cliente.objects.create(status='aguardando_provisao') + modulos_ativos.set()
            ├── signal post_save  (registry/signals.py) → _enfileirar_apos_commit (on_commit: só após o commit,
            │   já com os módulos gravados — criar fora da transação fazia o provisionamento ler módulos vazios)
            │       └── task_provisionar_cliente.delay(cliente.pk)  [Celery]
            │               └── MotorProvisionamento.executar()
            │                       ├── gera .env e stack.yml em CLIENTES_BASE_PATH/{slug}/
            │                       ├── docker stack deploy ... {slug}
            │                       ├── aguarda {slug}_web ficar Running (180s)
            │                       ├── aguarda GET /health/ → 200 (se CHECK_HTTP=true)
            │                       └── Cliente.status → 'ativo'
            └── task_enviar_email_boas_vindas.delay(cliente.pk)  [Celery]
                    └── enviar_email_boas_vindas()  (registry/email.py)
                            └── renderiza registry/email_boas_vindas.html → envia HTML
```

Cada etapa de provisionamento é registrada em `ProvisionamentoLog` via `MotorProvisionamento._log()`. Em falha, Celery retenta até 3x (delay 60s) e o status vai para `erro_provisao`.

### Modelos principais (`registry/models.py`)

| Modelo | Tabela | Descrição |
|---|---|---|
| `Cliente` | `registry_cliente` | Representa um cliente da plataforma |
| `Plano` | `registry_plano` | Planos comerciais com limites de recursos |
| `Modulo` | `registry_modulo` | Módulos ativáveis no ERP (ver tabela abaixo) |
| `Regiao` | `registry_regiao` | Regiões de placement cadastráveis no admin (Infraestrutura → Regiões). PK `slug` = valor do label `node.labels.region`; imutável após salvar, `PROTECT` contra exclusão com hosts. `anapolis`/`brasilia` criadas na migration `0024` |
| `HostInfraestrutura` | `registry_hostinfraestrutura` | Nós do Swarm por região. Sinalizador `status_conexao` (online/atencao/offline/nao_verificado) calculado por `registry/hosts.py` a partir do `docker node inspect` (manager) e do ping do worker do CP no nó (`task_pingar_host` → `agente_respondeu_em`, disco, nº de clientes); CPUs/memória (`cpus_swarm`/`ram_bytes_swarm`) e disco também vêm daí — não há mais campos manuais de CPU/RAM (migration `0032`); `task_verificar_hosts` a cada 5 min (migration `0029`), ao abrir o host e no botão Verificar agora. `regiao` é FK para `Regiao` na coluna `regiao` (migration `0025`); use `host.regiao_id` para o slug. Só a região é usada pelo CP para o placement — os demais campos são informativos. `recebe_novos_clientes` (migration `0039`): `hosts.host_para_novo_cliente()` escolhe o host do cliente novo (landing e valor inicial no admin) = ativo + marcado, com menos clientes (sem cancelados), Offline só se todos estiverem Offline; sem nenhum marcado, o primeiro host ativo |
| `ProvisionamentoLog` | `registry_provisionamentolog` | Log por etapa do provisionamento |
| `AtualizacaoVersao` | `registry_atualizacaoversao` | Histórico de upgrades de versão |
| `VerificacaoSaude` | `registry_verificacao_saude` | Snapshots de health check (online, código HTTP, latência). **Só o processo automático grava**: admin somente leitura (sem add/change/delete) com botão 🔄 Verificar agora; retenção de 30 dias |
| `DominioCliente` | `registry_dominiocliente` | Domínios próprios do cliente (aba **Domínios**), além do subdomínio: `modo` servir/redirecionar (301 para o principal), `principal` (no máximo um, sempre servir; sem ele vale o subdomínio → `Cliente.host_publico`/`url`), `incluir_www`. Substituiu `Cliente.dominio_custom` (migration `0035`). `Cliente.dominios_aplicados` guarda o que foi publicado no Cloudflare. Ver "Domínios próprios" abaixo |
| `DestruicaoCliente` | `registry_destruicaocliente` | Pedido de destruição + arquivo do backup final (Clientes → Clientes destruídos). FK `cliente` SET_NULL e cópia dos dados de identificação; `arquivado_ate` = conclusão + 90 dias, antes disso não se apaga. Ver `registry/destruicao.py` |
| `ConfiguracaoEmail` | `registry_configuracaoemail` | Singleton com credenciais SMTP (pk=1 sempre) |
| `ConfiguracaoAtualizacao` | `registry_configuracaoatualizacao` | Singleton (pk=1) da tela Verificar Atualizações: repositório Docker Hub do CP, usuário/token (criptografado, opcionais), status da conexão, versão disponível em cache e registro da última atualização iniciada pelo painel |
| `ConfiguracaoArmazenamento` | `registry_configuracaoarmazenamento` | Singleton (pk=1) com a conexão S3/RustFS dos backups (endpoint, bucket, access key, secret key **criptografada**) e o sinalizador `status_conexao` |
| `BackupCliente` | `registry_backupcliente` | Registro de cada backup por cliente (status, progresso, caminho do arquivo, `sha256`, `replicas_restauracao`). Origem `migracao` = gerado por uma migração de servidor (fora da retenção) |
| `MigracaoCliente` | `registry_migracaocliente` | Migração do stack de um cliente para outro nó (máquina de estados em `registry/migracao.py`). Uma ativa por cliente (constraint `migracao_unica_ativa_por_cliente`). `ponto_sem_volta_em` preenchido = destino aberto, sem volta automática. Spec: `docs/registry/migracao-cliente-entre-servidores.md` |
| `InstalacaoAgente` | `registry_instalacaoagente` | Cache das `SyncInstallation` do ERP de um cliente (uma por loja/máquina) — versão do SyncAgent/PDV instalada. Reconciliado por `registry.cp_pull.ColetorVersoes` |

### Módulos disponíveis (`registry/fixtures/initial_data.json`)

| `slug` | Nome | Descrição |
|---|---|---|
| `assistente_comercial` | Assistente Comercial | IA para suporte e sugestões no processo de vendas |
| `agents` | Agentes (Servidor MCP) | Acesso dos agentes de IA ao ERP pelo serviço `{slug}_mcp`. **Opt-in por cliente: nunca listar em plano da fixture** (o `carregar_dados_iniciais` o incluiria nos planos e ligaria o MCP sozinho) |
| `caixa` | Caixa | Frente de caixa (PDV) para registro de vendas presenciais |
| `cobranca` | Cobrança | Gestão de cobranças, boletos e inadimplência |
| `compras` | Compras | Pedidos de compra e controle de fornecedores |
| `cotacoes` | Cotações de Compras | Cotação com vários fornecedores e comparativo de custo real. Requer `compras`; fora dos planos |
| `melhor_envio` | Melhor Envio | Etiquetas de frete no orçamento/venda (ERP >= 1.28.0). A cotação no carrinho do site não depende do módulo; fora dos planos |
| `frete_tabela` | Tabela de frete | Frete próprio por faixa de CEP e peso no carrinho do site, página do produto e orçamento/venda (ERP >= 1.30.0). Sem o módulo a tabela não cota; fora dos planos |
| `mercadopago` | Mercado Pago | Pagamento do pedido do site pelo Mercado Pago (ERP >= 1.35.0; até o CP 1.8.0 chamava `pagamentos`). Cada instituição de pagamento terá módulo próprio; fora dos planos |
| `cashback` | Cashback | Saldo promocional do cliente ganho no site e nas vendas do ERP e usado como desconto na compra seguinte (ERP >= 1.41.0); fora dos planos |
| `google_merchant` | Google Merchant | Publica os produtos do site no Google (ERP com o app `google_merchant`); fora dos planos |
| `contratos` | Contratos | Emissão e acompanhamento de contratos com clientes |
| `dedetizacao` | Dedetização | Gestão de ordens de serviço de dedetização/controle de pragas |
| `ecommerce` | E-Commerce | Loja virtual integrada ao estoque do ERP |
| `financeiro` | Financeiro | Contas a pagar/receber, fluxo de caixa e conciliação |
| `flexo` | Flexo | Módulo flexível para fluxos customizados |
| `marketing` | Marketing | Campanhas, segmentação de clientes e automações |
| `mercadolivre` | Mercado Livre | Integração com anúncios e pedidos do Mercado Livre |
| `metas` | Metas Gamificadas | Definição e acompanhamento de metas com ranking |
| `notificacoes` | Notificações | Alertas internos e disparo de mensagens aos clientes |
| `ordens_servico` | Ordens de Serviço | Gestão de ordens de serviço genéricas, com fluxo simples ou por processo configurável |
| `radar_empresarial` | Radar Empresarial | Painel de indicadores estratégicos do negócio |
| `rh` | Recursos Humanos | Funcionários, folha de pagamento, benefícios e documentos de RH |
| `tarefas` | Tarefas | Gestão de tarefas e checklist por equipe |
| `yampi` | Yampi | Integração com a plataforma de e-commerce Yampi |

Todos os módulos têm `preco_mensal=0.00` — a cobrança é feita pelo plano. Planos definem quais módulos estão inclusos por padrão; o admin pode adicionar/remover módulos individualmente em cada cliente.

### Tasks Celery (`registry/tasks.py`)

| Função | Descrição |
|---|---|
| `task_provisionar_cliente` | Disparo automático via signal ao criar `Cliente` |
| `task_atualizar_versao` | Atualiza imagem Docker de uma instância ativa |
| `task_suspender_cliente` | Escala `{slug}_web` e `{slug}_cron` para 0. Disparada pelo signal ao salvar um status de `Cliente.STATUS_FORA_DO_AR` vindo de `STATUS_NO_AR`. Não altera o status |
| `task_reativar_cliente` | Escala `{slug}_web` e `{slug}_cron` para 1. Disparada pelo signal na transição inversa. Não altera o status |
| `task_verificar_saude_todas` | Apaga `VerificacaoSaude` com mais de 30 dias (`DIAS_RETENCAO_SAUDE`) e dispara health check em todos os clientes ativos/trial. Agendada pela migration `0030` (10 min) e passada a **15 min** pela `0033` (só se ainda estava nos 10 min do padrão) |
| `task_verificar_saude_cliente` | Faz GET `/health/`, grava `VerificacaoSaude` (HTTP de erro guarda o código real; sem resposta = `status_http=0` e `latencia_ms=None`; envia User-Agent `AraraSuite-CP/<versão>` — o Cloudflare devolve 403 ao `Python-urllib` padrão) e — de graça, do corpo `{"version": ...}` — atualiza `Cliente.versao_erp_detectada` |
| `task_coletar_versoes_cliente` | Consulta `GET /v1/cp/status` (fallback `/health/`) e grava a versão do ERP em execução + reconcilia `InstalacaoAgente`. Ver `registry.cp_pull.ColetorVersoes` |
| `task_coletar_versoes_todas` | Dispara `task_coletar_versoes_cliente` em todos os clientes ativos/trial. Agendada a cada 30 min pela migration `0030` |
| `task_enviar_email_boas_vindas` | Renderiza e envia o e-mail HTML de boas-vindas |
| `task_backup_clientes` | Gera `.tar.gz` do `CLIENTES_BASE_PATH` e mantém N versões |
| `task_iniciar_backup_cliente` | Etapa do manager: lê o config do cliente e despacha `task_backup_cliente` para a fila do nó do cliente (`registry/nos.py`). É o que o botão do admin chama. |
| `task_backup_cliente` | Roda **no nó do cliente** (fila `no.<hostname>`): pg_dump + mídia (`/app/media`) + config (recebido por argumento). Envia o `.tar.gz` ao bucket S3 (RustFS) e mantém 3 backups por cliente. |
| `task_restaurar_cliente` | Etapa do manager: escala web=0 e despacha `task_restaurar_no` para a fila do nó. |
| `task_restaurar_no` | Roda no nó: baixa o backup do bucket, restaura DB via psql e mídia via container alpine. Sempre aciona `task_finalizar_restauracao`, mesmo com erro. |
| `task_verificar_armazenamento` | Testa a conexão com o bucket e atualiza o sinalizador de `ConfiguracaoArmazenamento`. Agendada a cada 15 min pela migration `0030` |
| `task_verificar_atualizacao` | Consulta o Docker Hub e grava a versão disponível do CP (Configurações > Verificar Atualizações). Agendada a cada 6 h pela migration `0030` |
| `task_finalizar_restauracao` | Etapa do manager: devolve web **e cron** às réplicas de antes (`replicas_app`; sem ele, web=1) e libera o backup. |
| `task_migracao_iniciar` / `task_migracao_avancar` | Manager: disparam as sondas e recebem o resultado de cada etapa da migração de servidor (`registry/migracao.py::avancar`). Eventos fora de hora são ignorados |
| `task_migracao_sondar` / `task_migracao_manifesto` / `task_migracao_teste_interno` | Nó (`no.<hostname>`): gates G5/G9–G11, inventário exato (linhas por tabela, migrations, arquivos+hash dos volumes) e `/health/` por dentro do container antes de expor no Traefik |
| `task_destruicao_iniciar` / `task_destruicao_backup_terminado` / `task_destruicao_executar` | Manager: param o ERP e disparam o backup final, conferem o backup e destroem (ou religam e desistem). Ver `registry/destruicao.py` |
| `task_vigiar_migracoes` | Beat a cada 1 min (criado pela migration `0027`): etapa parada antes do ponto sem volta → volta para a origem; depois → `exige_intervencao` |

### Infraestrutura por cliente

O `MotorProvisionamento` (`registry/provisioning.py`) gera um Docker Swarm stack com três serviços: `{slug}_web` (ERP Django), `{slug}_db` (PostgreSQL+pgvector), `{slug}_redis`. Também `{slug}_cron` (executor de crons, env/volumes copiados do web) e `{slug}_mcp` (Servidor MCP do ERP, ligado pelo módulo `agents` do cliente, **com env próprio e sem volumes**: nunca copiar o env do web para ele) — ver `docs/registry/servico-mcp-por-cliente.md`. O placement usa `node.labels.region == {regiao}` do `HostInfraestrutura` associado. Os arquivos ficam em `CLIENTES_BASE_PATH/{slug}/`.

**Método `destruir()`:** remove o stack, aguarda 15s, remove volumes (`pgdata`, `media`, `backups`), apaga o diretório e deleta o registro do banco. **Nunca chamar direto de view/ação:** o único caminho é o botão **Destruir…** (`registry/destruicao.py`): superusuário ou permissão `registry.destruir_cliente`, senha do próprio usuário + slug + motivo, ERP parado, backup final (`origem='destruicao'`, chave `arquivados/<slug>/<id>/`, fora da retenção) conferido (concluído, no bucket, SHA-256, com o banco) e só então `destruir()`. `DestruicaoCliente` sobrevive ao cliente e só pode ser apagado depois de 90 dias. Sem ação em lote e `ClienteAdmin.has_delete_permission = False`. Doc: `docs/registry/destruicao-cliente-segura.md`.

**Reuso de credenciais no re-provisionamento:** ao re-provisionar, o motor lê o `.env` existente e reaproveita `POSTGRES_PASSWORD` e `DJANGO_SUPERUSER_PASSWORD` para não conflitar com volumes pgdata já existentes.

### Admin do django-celery-beat

O admin do `django_celery_beat` é **completamente sobrescrito** em `registry/celery_beat_pt.py` e importado no final de `registry/admin.py`. Os verbose_names dos modelos são monkey-patched (ex: `PeriodicTask` → "Tarefa Periódica"). Não edite o admin do celery beat fora desse arquivo.

## Sistema de e-mail (`registry/email.py`)

**Regra crítica:** a configuração de e-mail vem **exclusivamente do banco** (`ConfiguracaoEmail`). Não há fallback para `.env` ou `settings.py`. Se não houver registro no banco, as funções lançam `RuntimeError`.

### Funções

| Função | Descrição |
|---|---|
| `obter_conexao_email()` | Retorna uma conexão SMTP configurada via DB |
| `enviar_email(assunto, corpo, destinatarios, *, html=False)` | Envia e-mail simples ou HTML |
| `enviar_email_boas_vindas(cliente)` | Renderiza `email_boas_vindas.html` e envia |

### Backend sem verificação SSL

`_SmtpSemVerificacaoSSL` — subclasse de `EmailBackend` que sobrescreve `ssl_context` com `check_hostname=False` e `CERT_NONE`. Usado quando `ConfiguracaoEmail.email_verificar_ssl=False`. Necessário para servidores com certificado self-signed ou hostname mismatch.

### Template do e-mail (`registry/templates/registry/email_boas_vindas.html`)

HTML puro com estilos inline (compatível com clientes de e-mail). Visual dark mode inspirado na landing page: fundo `#0f172a`, gradiente índigo→violeta, card de dados de acesso (URL, usuário `admin`, senha do `ProvisionamentoLog`), passos numerados e botão CTA.

## Admin (`registry/admin.py`)

### ClienteAdmin

- **`status_badge`** — pill colorida por status usando `_STATUS_CORES`
- **`painel_acesso`** — tabela com URL, usuário `admin` e senha inicial extraída do `ProvisionamentoLog` etapa `criar_superuser`
- **`badge_isencao`** — badge visual de situação de cobrança
- **`acoes_provisionamento`** — botões: ⚙ Aplicar Configurações, ☁ Configurar Cloudflare, Re-provisionar, Destruir… (tela de confirmação com senha, backup final arquivado 90 dias), ✉ Reenviar Boas-vindas
- **Página do Cliente em abas (Unfold):** Cadastro · Acesso e Infraestrutura · Plano e Faturamento · Versões · Status e Ações · Backups (fieldsets com `classes: ['tab']`; os campos das antigas 11 seções foram fundidos, sem perder nenhum) e os históricos como abas (`tab = True` nos inlines). `registry/static/registry/abas_cliente.js` lembra a aba das duas barras (fieldsets dentro de General e inlines em `#tabs-items`), abre o inline que tiver erro de validação e abre **Backups** ao acompanhar uma operação.
- **`lista_backups`** — seção "Backups" com botão 💾 Novo Backup, **console ao vivo** (ver "Backup completo por cliente"), tabela de histórico com barra de progresso, 📜 Log por backup, links ⬇ Baixar e ↩ Restaurar
- **`versao_atual`** — seção "Versão Atual": 3 linhas resumo (ERP em execução, alvo e versão disponível no Docker Hub; SyncAgent; PDV Local) + tabela de todas as `InstalacaoAgente` (instalação, versão, visto por último, badge de conectividade) + botão 🔄 Verificar versões agora (`/<pk>/coletar-versoes/` → `task_coletar_versoes_cliente`, redireciona com `?coletando=1` e a página recarrega em ~5s). A versão disponível do ERP é consultada em segundo plano, com cache de 60 s; o botão Atualizar confirma a versão publicada e enfileira `task_atualizar_versao`, com trava anti-downgrade. Dados em execução vêm de `registry.cp_pull` — ver seção abaixo.
- **`col_disco`** (coluna Disco da lista) — `Cliente.disco_bytes` = soma dos volumes `{slug}_pgdata/_media/_backups` no nó do host (tooltip com o detalhe e a hora). Medido por `du -sk` num container alpine (`volumes.tamanho_volumes_clientes`) dentro do `task_pingar_host`, no máximo a cada 30 min por host (`hosts.medir_disco_clientes_agora`); só os clientes cujo `host` é o host pingado recebem a medida (resíduos de migração no nó não contam). Não inclui os backups no bucket. Doc: `docs/registry/release-disco-por-cliente.md`.
- **Ações em lote:** só `acao_reprovisionar` (destruir é um cliente por vez, pela tela de confirmação)
- **URLs customizadas:** `/<pk>/reprovisionar/`, `/<pk>/destruir/`, `/<pk>/reenviar-boas-vindas/`, `/<pk>/coletar-versoes/`, `/<pk>/backup/`, `/<pk>/backups/<id>/download/`, `/<pk>/backups/<id>/restaurar/`, `/<pk>/backups/<id>/status/`

### ConfiguracaoAtualizacaoAdmin (Configurações > Verificar Atualizações)

- Singleton; o item da sidebar redireciona direto ao formulário. Mostra **versão atual** (`settings.VERSION`), **versão disponível** (maior tag `X.Y.Z` do repositório no Docker Hub, comparação numérica) e a situação (Atualizado / Atualização disponível / Não foi possível verificar / Não verificado), atualizadas ao vivo ao abrir a tela (`verificar/`, cache de 60 s; **Verificar agora** força).
- A lista de tags de `emporioautomacao/ararasuite-cp` é **pública**: usuário/token do Docker Hub são opcionais (token criptografado, nunca reexibido).
- **Botão Atualizar** (`atualizar/<versao>/`: GET confirma, POST executa; **só superusuário**): lógica em `registry/atualizacoes.py`. Um **container auxiliar destacado** (imagem atual do `web`, `docker.sock` + `/root/.docker`) roda `docker service update --with-registry-auth --update-failure-action pause --detach=false --image <repo>:<versão>` em `celery` → `beat` → `agente-no` → `web` (web por último; `db`/`redis` nunca). Recusa downgrade/mesma versão, versão inexistente no Docker Hub, ambiente sem Swarm manager, stack não identificado e atualização em andamento. Em dev (sem Swarm) o botão não aparece.
- O log fica no container auxiliar (`cp-atualizador-<versão>-<ts>`, sem `--rm`) e a tela mostra Em andamento / Concluída / Falhou, iniciada/concluída em (data e hora, duração) e as últimas linhas com a hora local de cada uma (`docker logs --timestamps`). Enquanto em andamento o bloco **se atualiza sozinho** (`andamento/`, JSON a cada 3 s; tolera o web fora do ar durante a troca e recarrega a página ao terminar).
- **Versão do CP:** **Versão do release = versionamento semântico `MAJOR.MINOR.PATCH`, como o contrato `sync` e o SyncAgent** (regra desde 2026-11-25; antes era só `+1` no último número): **MAJOR** = mudança incompatível (exige ação manual na implantação, remove/renomeia algo que cliente, CP ou SyncAgent usam, ou o par com o SyncAgent/CP passa a ter ordem obrigatória que quebra quem não seguir); **MINOR** = recurso novo compatível (tela, campo, endpoint, migration aditiva) — zera o PATCH; **PATCH** = só correção, sem recurso novo. Mistura de recurso e correção é MINOR. Escolher pelo conteúdo do diff e passar `-Bump major|minor|patch` ao script (`-CreateNewVersion` sem `-Bump` é recusado; `-NewVersion` precisa ser maior que a atual). **Primeiro release no padrão novo sai `1.0.0`** (`-Bump major`). A cada release, acrescentar a entrada da versão no topo do `CHANGELOG.md` (o que mudou em 2-5 linhas + a ordem de implantação quando houver par com CP/SyncAgent), no mesmo commit da documentação. Comparações de versão (trava anti-downgrade do CP, `guarda_versao`, Verificar Atualizações) são numéricas por parte, então `1.0.0` > `0.0.64` sem ajuste. Ver `docs/registry/versionamento-semantico-releases.md`. Script local `.claude/skills/cp-release-docker/scripts/release_docker.ps1` (fora do git, `.gitignore`) aceita `-Bump`; mensagem com aspas ou várias linhas: commit antes com `git commit -F` e script com `-KeepCurrentVersion -SkipCommit`.
- **Depois de atualizar, ajustar `CP_VERSION` no stack do Portainer** — o painel altera os serviços direto no Swarm; um redeploy do stack com `CP_VERSION` antigo é recusado no boot (`guarda_versao`) e o painel não sobe até o stack apontar para a versão atual ou maior. **Exceção:** se o `web` roda em `latest` (`atualizacoes.stack_usa_latest`; guarda a tag anterior em `atualizacao_tag_anterior`), o aviso é trocado por "um redeploy com Re-pull image também traz a versão mais recente". Doc: `docs/registry/release-verificar-atualizacoes.md`.

### ConfiguracaoArmazenamentoAdmin (Configurações > Armazenamento)

- Singleton (Add oculto se já existe; Delete desativado). Campos: endpoint de acesso, endpoint público, bucket, access key, secret key, região.
- **Secret key criptografada** (`registry/cripto.py`: Fernet derivado de `SECRET_KEY`); o campo nunca reexibe o valor e, vazio, mantém o atual. Trocar a `SECRET_KEY` do CP exige salvar a secret de novo.
- **Sinalizador de status** (pill 🟢 Conectado / 🟡 Atenção / 🔴 Erro / ⚪ Não testado + mensagem): o change form consulta `verificar/` (JSON) ao abrir e atualiza ao vivo; também no `list_display`. Salvar roda o teste; botão **🔌 Testar conexão agora** (`testar-conexao/`).
- Teste (`storage_backup.testar_conexao`): `head_bucket` → grava/lê/apaga um objeto em `_cp-healthcheck/` → `GET <endpoint público>/health` (falha aqui = *Atenção*, não *Erro*). Envio de backup bem-sucedido chama `registrar_envio_ok` (não apaga um *Atenção*); falha de envio vira *Erro*.
- URLs: `/testar-conexao/`, `/verificar/`.

### ConfiguracaoEmailAdmin

- Singleton — botão "Add" oculto se já existe registro; Delete desativado
- Campo senha usa `PasswordInput(render_value=True)`
- Botão **"Enviar e-mail de teste para mim"** chama `/_view_testar_email/` de forma síncrona
- URL customizada: `/testar-email/`

## Sidebar (UNFOLD)

Definida em `core/settings.py` via `UNFOLD["SIDEBAR"]["navigation"]`. Grupos:

| Grupo | Itens |
|---|---|
| Clientes | Clientes, Planos, Módulos, Migrações de servidor, Clientes destruídos, Hosts de Infraestrutura, Verificações de Saúde |
| Agendamentos | Tarefas Periódicas, Intervalos, Crontabs |
| Configurações | E-Mail, Cloudflare, Armazenamento, Verificar Atualizações, Ajuda |

CSS customizado em `registry/static/registry/admin_custom.css` — melhora visibilidade de inputs no dark mode (bordas e fundo distintos do background).

## Padrões importantes

### Encoding no Windows

Ao gerar fixtures no Windows, **nunca** use redirecionamento de shell (`>` ou `Out-File`) — isso usa `cp1252` e corrompe caracteres acentuados. Use sempre o script via `manage.py shell`:

```python
import io
from django.core.management import call_command

buf = io.StringIO()
call_command('dumpdata', 'registry.Modulo', 'registry.Plano', '--indent', '2', stdout=buf)
with open('registry/fixtures/initial_data.json', 'w', encoding='utf-8', newline='\n') as f:
    f.write(buf.getvalue())
```

Pelo mesmo motivo, evite `print()` com caracteres especiais (`→`, `✓`, etc.) em shells Windows — use strings ASCII no console.

### Updates no Celery

Dentro de tasks Celery, nunca use `instance.save(update_fields=[...])` — use sempre `Modelo.objects.filter(pk=id).update(...)`. O objeto em memória fica obsoleto entre retentativas e `save(update_fields=)` levanta `NotUpdated` se nenhuma linha for afetada.

### `docker stack deploy` em retentativas

O deploy é idempotente mas retorna erro se algum serviço já existe. O `MotorProvisionamento` trata isso ignorando erros que contenham `'AlreadyExists'` no stderr.

### Worker Celery e dependências

O worker inicializa `django.setup()` completo, o que importa todos os `INSTALLED_APPS` inclusive `unfold`. Se a imagem Docker do worker for antiga (antes de `unfold` ser adicionado), ela vai falhar na inicialização. Solução: `docker compose -f docker-compose.dev.yml build celery`.

### Worker Celery no Windows (dev local)

O pool padrão `prefork` do Celery falha no Windows com `WinError 5 (Acesso negado)` e `WinError 6 (Identificador inválido)` nos processos filhos (`billiard`). Sempre usar `--pool=solo` em dev no Windows:

```powershell
.\venv\Scripts\python.exe -m celery -A core worker --loglevel=info --pool=solo
```

Em produção (Linux/Docker) o prefork padrão funciona normalmente — não adicionar `--pool=solo` na imagem de produção.

### Backup completo por cliente

**Multi-nó (Swarm):** `docker ps/exec/cp/run` só enxergam o daemon do nó local, e os serviços do cliente rodam em workers (`node.labels.region`), não no manager onde o Celery principal roda. Por isso o backup/restauração roda no **worker Celery do nó do cliente**:

- `registry/nos.py::fila_do_cliente(slug)` descobre o nó via `docker service ps {slug}_db` e devolve a fila `no.<hostname>`; sem Swarm (dev) ou se o serviço não for achado, cai em `celery`.
- `stack-prod.yml`: o serviço `agente-no` (`mode: global`, `node.role != manager`, **`node.platform.arch == x86_64`** — a imagem do CP é só `linux/amd64`; um nó ARM ficaria com a tarefa em `pending` para sempre, entrypoint `entrypoint-agente.sh`, sem `migrate`) consome só `no.<hostname>`. O `celery` do manager consome `celery,no.<hostname-do-manager>`. O `agente-no` **não monta pasta do host** (`CP_BACKUP_DIR=/tmp/cp-backups` dentro do container), então um worker novo não exige nenhuma preparação: só entrar no Swarm. No manager, `web`/`celery` continuam com o bind de `/opt/backups/cp`.
- O `.env`/`stack.yml` do cliente só existem no manager: `task_iniciar_backup_cliente` os lê e passa em `config_files` (base64) para a task do nó.
- **Bucket:** `registry/storage_backup.py` (boto3, path-style) lê a conexão de `ConfiguracaoArmazenamento` (Admin > Configurações > Armazenamento) — **não há variáveis de ambiente nem fallback**; sem cadastro completo, o backup falha cedo com "Armazenamento de backups não configurado". `BackupCliente.arquivo_path` guarda `s3://clientes/{slug}/arquivo.tar.gz` e o disco do nó é só temporário (backups antigos com caminho local continuam sendo baixados/restaurados). Download no admin = redirect para link temporário (presigned, usando o endpoint público). Upload manual também vai ao bucket. Retenção apaga os objetos excedentes.
- **RustFS em produção:** `stack-rustfs.yml` (colar no Portainer; serviço fixo em `servidorubuntuanptruenas`, volume local, Traefik `web`). O CP **não depende de rede compartilhada** com o RustFS: na tela de Armazenamento use o endereço público (`https://<S3_DOMAIN>`) como endpoint de acesso e como endpoint público. A rede overlay `storage-net` (criada pelo `stack-rustfs.yml`) é só um atalho interno **opcional** (`http://rustfs-s3:9000`) que exige anexá-la a `web`, `celery` e `agente-no`. Detalhes na seção 10 do guia.
- `BackupCliente.no` guarda o hostname do nó que gerou o backup.
- Limitação: se o worker do nó não estiver rodando, a task fica na fila e (na restauração) o web do cliente permanece em 0 réplicas até o agente voltar.
- **Console ao vivo** (tela do Cliente, aba Backups): `BackupCliente.log`/`log_restauracao` recebem uma linha por etapa (`registry/log_operacao.py::LogOperacao`, `.update()` + `Concat`, nunca `save(update_fields=)`) e `atividade_em` é o heartbeat. Comandos longos (pg_dump, docker cp, compactação, upload/download, psql) rodam via `rodar_com_pulso()` numa **thread** — **todo acesso ao banco fica na thread principal** (a thread só executa o comando; a `ConfiguracaoArmazenamento` é resolvida antes). O JS está em `registry/console_backup.py` (polling de `…/backups/<id>/status/`: `log`, `decorrido_s`, `sem_atividade_s`, `aguardando_worker`, `sem_inicio`, `ativo_operacao`). Estados: ● executando (<30 s sem atividade), ⚠ possível travamento (≥30 s), ✖ provavelmente travado + **Interromper** (≥120 s; `POST …/interromper/`, na restauração religa o web). Abre via `?acompanhar=<id>[&op=restauracao]` ou quando há operação ativa; ao terminar atualiza só a tabela (`#bk-tabela`). Dump compactado com gzip **nível 6** (o 9 levava dezenas de segundos). Doc: `docs/registry/release-console-backup-ao-vivo.md`.
- Guia completo (deploy, verificação, troubleshooting): `docs/registry/backup-multi-no.md`.
- **Volumes:** `registry/volumes.py` sempre roda `docker volume inspect` antes de montar um volume (`docker run/create -v` criaria um vazio). Restauração confere o `sha256` do backup antes de tocar no banco e espera o Postgres aceitar conexão **TCP** (`pg_pronto`; o servidor temporário do initdb só escuta socket).
- **Comandos de Swarm só no manager:** `registry/swarm.py` (réplicas, scale, label do Traefik, nós por região). Postgres/volumes só no nó: `registry/volumes.py`.

### Trava anti-downgrade

Doc: `docs/registry/trava-anti-downgrade.md`. Nenhum caminho baixa a versão de CP, ERP ou SyncAgent/PDV, e não existe desvio: corrigir uma versão ruim é publicar um número maior.

- **Boot:** `manage.py guarda_versao verificar|registrar` (ERP e CP; tabela `guarda_versao` criada por SQL, porque roda antes do `migrate`). `registrar` vem antes do `migrate`. O cron do ERP troca o entrypoint, então a verificação dele fica em `executar_crons`. **Migrations:** só bloqueia número maior que o último em disco; migration apagada do repositório não pode derrubar cliente (`mercadolivre` 0002–0009).
- **Painel:** toda tag nova de ERP passa por `registry/versoes.py` (`resolver_versao`/`exigir_sem_downgrade`) antes de gravar arquivo ou chamar o Docker; versão vista passa por `registrar_versao_vista`. `Cliente.versao_erp_maxima` só sobe e `Cliente.versao_erp` não entra na referência (é só o alvo, pode ter sido digitado errado). `latest` só na primeira implantação.
- **Restauração:** `BackupCliente.versao_erp` + `exigir_restauracao_compativel`, antes de parar o web.
- **CP:** `--update-failure-action pause`, nunca `rollback`.

### Migração de servidor

Botão **🚚 Migrar servidor** (aba Acesso e Infraestrutura → `/<pk>/migrar/`). Orquestração em `registry/migracao.py`; spec, achados, gates G1–G13 e runbook em `docs/registry/migracao-cliente-entre-servidores.md`. Regras que o código garante e os testes (`registry/tests/test_migracao.py`) cobrem:

- O destino sobe por `MotorProvisionamento.executar(modo_migracao=True)`: `stack-migracao.yml` com web/cron em 0 e `traefik.enable=false` (o `stack.yml` em disco continua o normal); exige os 3 segredos no `.env` (`SEGREDOS_ENV`); não mexe em status/`data_ativacao`; não espera o web.
- **Nunca expor um ERP vazio nem voltar ao banco antigo depois de expor:** o SyncAgent trata `401 refresh_token_invalid` como definitivo e exige novo código de ativação (`pdv-local/.../ErpActivationClient.cs`).
- Ponto sem volta = `definir_traefik(web, True)` em `abrir()`; `ponto_sem_volta_em` é gravado antes.
- Com migração ativa: cadastro do cliente somente leitura e views de backup/restaurar/reprovisionar/destruir/aplicar recusam (`_bloqueado_por_migracao`); `task_suspender/reativar/atualizar_versao` se reagendam (5 min).
- **Host do Cliente somente leitura depois de implantado** (`admin._host_editavel`): editável só no cadastro novo, em cliente nunca ativado (`aguardando_provisao`/`erro_provisao` sem `data_ativacao`) ou legado sem host. Trocar o host à mão e re-provisionar subiria o banco vazio no nó da região nova; a migração troca o host sozinha (`migracao._implantar`, via `.update()`).
- **Datas em `format_html`:** formatar antes (`timezone.localtime(dt).strftime(...)`) e passar como `{}`. `{:%d/%m}` falha porque o `format_html` converte os argumentos em `SafeString`, e o admin engole o `ValueError` de campo readonly mostrando "-": foi assim que o botão Migrar servidor sumiu de todo cliente com migração no histórico (0.0.54).
- Volumes residuais nunca são apagados automaticamente (`volumes_residuais`). Só pelo botão **🧹 Remover agora** da página da migração (só superusuário, migração terminada): `migracao.limpar_residuais` recusa se o cliente tiver operação ativa ou se o `{slug}_db` rodar no nó dos resíduos, e `task_migracao_limpar_residuais` (fila do nó) recusa no nó errado ou com container do stack rodando ali; `volumes.remover_volume` remove as tarefas paradas que referenciam o volume e recusa se algum container em execução o usa. O que não sair fica em `volumes_residuais`. Migração em `exige_intervencao` não grava `volumes_residuais`: `migracao.residuais_da_migracao` presume os do destino quando houve `host_trocado` e **não** houve `ponto_sem_volta_em` (destino nunca exposto), e a limpeza então exige o `{slug}_db` rodando no nó de origem.
- **Toda requisição ao endereço público de um cliente passa por `registry/http_publico.py`** (User-Agent `AraraSuite-CP/<versão>`): o Cloudflare responde 403 ao `Python-urllib/x.y`. Sem isso o `health_publico` da migração (volta e abertura) esperava 300 s e a migração terminava em "exige intervenção", e o `_aguardar_http` do provisionamento falhava.
- Com web/cron em 0 o Docker não cria `{slug}_media`/`{slug}_backups` no destino (só o `_db` iniciou). A restauração da migração chama `restaurar_pasta_no_volume(..., criar_se_ausente=True)`, que cria o volume com o rótulo `com.docker.stack.namespace`; a restauração normal continua recusando volume ausente.
- Tela da migração: polling de `…/migracaocliente/<pk>/andamento/` (JSON: `log` cru + HTML de `cabecalho`/`verificacoes`/`acoes`) a cada 3 s, trocando só a parte que mudou — sem `location.reload()`. O log só rola até o fim se já estava no fim.

O `task_backup_cliente` cria um `.tar.gz` (em `CP_BACKUP_DIR/clientes/{slug}/` no nó, até o envio ao bucket) contendo três entradas:

| Entrada no arquivo | Origem | Conteúdo |
|---|---|---|
| `db.sql` | `docker exec {slug}_db pg_dump --clean --if-exists` | Dump completo do PostgreSQL (inclui pgvector/RAG) |
| `media/` | volume `{slug}_media` via container auxiliar (`registry/volumes.py`) — funciona com o web parado | Arquivos enviados pelos usuários |
| `backups/` | volume `{slug}_backups` (idem) | Backups internos do ERP |
| `config/` | `CLIENTES_BASE_PATH/{slug}/` | `.env` e `stack.yml` do cliente |

**Retenção:** 3 backups por cliente (arquivos e registros no banco), **apenas entre backups `origem='automatico'`**. O excedente é removido automaticamente. Backups `origem='manual'` (ver "Importar backup" abaixo) nunca entram nessa contagem nem são apagados por ela.

**Progresso:** o campo `BackupCliente.progresso` (0–100) é atualizado em cada etapa. O admin faz polling a cada 2s no endpoint `/<pk>/backups/<id>/status/` e recarrega a página ao concluir.

**Backups parciais e vazios:** cada etapa (DB, mídia, config) que não encontra seu container/diretório, ou cujo comando (`pg_dump`/`docker cp`) falha, é registrada em uma lista de avisos. Se **nenhuma** etapa capturar conteúdo, o backup **não** é marcado como concluído — vai para `status='erro'` com `mensagem` explicando o motivo (arquivo `.tar.gz` é removido). Se ao menos uma etapa capturou algo, o backup fica `status='concluido'`, mas os avisos das etapas que falharam ficam em `mensagem` e aparecem como um aviso ⚠ na lista de backups do admin. Isso vale tanto para dev local sem containers ativos quanto para falhas reais em produção (ex: `pg_dump` com senha incorreta, container derrubado no meio do `docker cp`). Em dev local sem nenhum container do cliente e sem `CLIENTES_BASE_PATH/{slug}/`, o resultado esperado hoje é `status='erro'` (e não mais um arquivo vazio "concluído").

**Importar backup existente:** o botão "⬆ Importar Backup" (`_view_upload_backup`, `registry/admin.py`) permite enviar um `.tar.gz`/`.tgz` do PC do usuário. O arquivo é gravado via streaming (`request.FILES['arquivo'].chunks()`, sem storage/`FileField` do Django — o projeto não usa `MEDIA_ROOT`) em `CP_BACKUP_DIR/clientes/{slug}/manual_{slug}_{timestamp}.tar.gz`, e o `BackupCliente` criado com `origem='manual'`. A validação é só estrutural (`tarfile.is_tarfile` + checar se há `db.sql`/`media/` entre os membros) — não garante compatibilidade com a versão do ERP do cliente; ausências viram aviso em `mensagem`, sem bloquear o upload. Em produção, arquivos muito grandes podem esbarrar no timeout do gunicorn (`--timeout 120` em `entrypoint.sh`) — não tratado, é uma limitação conhecida.

**Restauração:** `task_restaurar_cliente` (manager) escala `{slug}_web=0` e `task_restaurar_no` (nó) restaura o banco via `psql -v ON_ERROR_STOP=1` e a mídia via container auxiliar (alpine) que monta o volume `{slug}_media` e recebe os arquivos por `docker cp` (`tasks._restaurar_midia`; **sem bind mount de pasta do host**), depois `task_finalizar_restauracao` (manager) reinicia `{slug}_web=1`. O serviço web é sempre reiniciado mesmo em caso de erro parcial. Assim como no backup, cada etapa que não encontra o container ou cujo comando falha vira um aviso — gravado em `BackupCliente.mensagem_restauracao` (campo separado de `mensagem`, que é sobre a *criação* do backup) e exibido como um segundo ⚠ na lista do admin. Mensagem vazia = última restauração sem erros.

**Caminhos absolutos nos comandos Docker (Windows):** `backup_base`/`restore_dir` são construídos com `.resolve()` sobre `Path(os.getenv('CP_BACKUP_DIR', '/opt/backups/cp'))`. Sem isso, no Windows, `Path('/opt/backups/cp')` produz um caminho "enraizado mas sem drive letter" (`\opt\backups\cp`, sem `D:`) — o Python consegue ler/escrever nele normalmente (resolve contra o drive do processo), mas `docker run -v <path>:...` rejeita esse formato com "not a valid Windows path". Isso já causou uma restauração de mídia silenciosamente quebrada em dev local (o `docker cp` do backup tolerou o caminho por sorte de CWD; o `docker run -v` da restauração, não).

### Auth do registry privado no Swarm

O `stack-prod.yml` monta `/root/.docker` do host manager nos containers `web` e `celery` com `read_only: true`. Isso permite que `docker stack deploy --with-registry-auth` embuta as credenciais do DockerHub e os workers Swarm consigam puxar a imagem privada.

### Label do Traefik e troca de domínio

O botão **"Aplicar Configurações"** (`_view_aplicar_modulos`) atualiza via `docker service update --env-add` as variáveis `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `SITE_URL`, `MODULOS_ATIVOS`, `TEMA_SITE`, `CP_CLIENTE_ID` e `CP_CLIENTE_NOME`. Ele também **sempre** atualiza a label do router principal do Traefik:

```python
'--label-add', f'traefik.http.routers.{slug}-erp.rule=Host(`{subdominio}`)',
```

**Por que isso importa:** se o `subdominio` do cliente for alterado no admin (ex.: migração de domínio de `ararasuite.com.br` para `jfnbrasil.com.br`), apenas atualizar o campo no banco não basta — a label do Traefik no serviço Docker ainda aponta para o domínio antigo. O wildcard DNS do domínio antigo continua roteando tráfego para o container, que agora rejeita o host com `DisallowedHost`. Clicar em "Aplicar Configurações" corrige ALLOWED_HOSTS e a label do Traefik de uma vez.

### Domínios próprios (vários por cliente)

Doc: `docs/registry/dominios-multiplos.md`; operação (e-mail externo, zona, nameservers, armadilhas): `docs/registry/dominio-proprio-email-externo.md`. Criar a zona **com importação** no Cloudflare antes do Aplicar: sem zona, `cloudflare.sincronizar` cria uma vazia (`jump_start: False`) e o MX some na troca de nameservers. Lógica pura em `registry/dominios.py`, Cloudflare em `registry/cloudflare.py`. Salvar a aba Domínios não publica nada; o **Aplicar Configurações** publica e remove:

- **Env:** `ALLOWED_HOSTS`/`CSRF_TRUSTED_ORIGINS` = subdomínio + domínios `servir`. Os `redirecionar` e os `www.` ficam de fora (o redirect é no Traefik).
- **Traefik:** routers `{slug}-erp-custom-{dominio com . → _}` (+ `-www`) e middlewares `{slug}-redir-{alvo}`. `dominios.args_reconciliar` lê as labels atuais (`swarm.labels_do_servico`) e dá `--label-rm` em toda label dos prefixos `routers.{slug}-erp-custom`, `middlewares.{slug}-redir-` e o legado `middlewares.{slug}-www-redirect` que não está no desejado. Nunca mexe em `{slug}-erp`. No `stack.yml`, `dominios.labels_yaml` escapa `$` → `$$`.
- **Cloudflare:** zona achada subindo os níveis (`erp.loja.com.br` → `loja.com.br`). Removidos = `dominios_aplicados − desejados`, nunca hostname que hoje é de outro cliente. CNAME só é apagado se apontar para o nosso tunnel, e a zona nunca é apagada. Falha mantém o removido em `dominios_aplicados` para a próxima tentativa.
- `SITE_URL` continua sempre o subdomínio. O health check, o `cp_pull`/`cp_push` e o e-mail usam `Cliente.host_publico`.
- Domínio com acento é gravado em punycode. Trocar o principal num salvamento só funciona (`DominioCliente.get_constraints` tira a constraint do principal do `full_clean`; `_DominiosFormSet.save` desmarca o antigo antes). **Não** pôr em "Redireciona" domínio onde um SyncAgent/PDV foi ativado: o Traefik responde 308, mas o .NET descarta o `Authorization` no redirect (401).
- Testes: `test_dominios.py`, `test_dominios_playwright.py` e o E2E opcional `test_dominios_swarm_e2e.py` (`CP_E2E_SWARM=1`, Swarm local descartável; passos na doc). Release: `docs/registry/release-dominios-multiplos.md`.

### Página de serviço indisponível (catch-all do Traefik)

Host sem roteador cai no roteador `cp-indisponivel` (labels do `web` em `stack-prod.yml`, prioridade 1). O `replacepath` troca qualquer caminho por `/_indisponivel/`, respondido por `registry/pagina_indisponivel.py`, **primeiro** item de `MIDDLEWARE` (antes do `ALLOWED_HOSTS`, sem banco). Publicar a imagem antes de aplicar as labels. Só cobre o que o ERP não responde; os erros do ERP no ar ficam nos templates do ERP. Middleware `errors` do Traefik, se vier, só com 502–504: 4xx/500 trocaria o JSON da API de que o SyncAgent depende. Doc: `docs/registry/pagina-indisponivel.md`.

### Status do Cliente controla as réplicas

Salvar no admin um status de `Cliente.STATUS_NO_AR` (ativo, trial, atualizando) para `STATUS_FORA_DO_AR` (suspenso, cancelado, trial_expirado) para web e cron; o caminho inverso religa (`signals._cliente_entrou_ou_saiu_do_ar`, com `confirma_status_cliente.js` pedindo confirmação; o JS espelha as duas listas). Regras: disparar em `transaction.on_commit` (a task confere o status gravado); as tasks nunca alteram o status; status de provisionamento não mexem em réplicas (cliente pode não ter serviço). Cron criado com o cliente fora do ar nasce em 0 e `atualizar_versao` não espera o web em 0. `.update()` não dispara o signal. **Re-provisionar** sobe o stack com 1 réplica e marca `ativo`: religa de propósito. Doc: `docs/registry/status-cliente-no-ar.md`.

### `SITE_URL` da instância (URL pública do ERP)

`registry/provisioning.py::site_url_cliente(cliente)` = `https://<subdominio>` — **sempre o subdomínio**, nunca o domínio próprio (o domínio próprio depende de o cliente trocar os nameservers no Cloudflare; um link já enviado com DNS pendente quebraria). Gravado no `.env`/`environment` no provisionamento e reaplicado pelo **"Aplicar Configurações"** (clientes já provisionados só recebem ao clicar no botão). O ERP usa em tudo que sai sem request: link de peça de campanha no WhatsApp, imagens do HTML no e-mail, "abra no navegador", QR do portal de O.S., PDFs por cron. Doc: `docs/registry/site-url-instancias.md`.

### Vínculo CP → ERP para a ativação do SyncAgent (`CP_CLIENTE_ID`)

O `MotorProvisionamento` grava `CP_CLIENTE_ID` (= `str(cliente.id)`, o UUID do `Cliente` no CP) e `CP_CLIENTE_NOME` (= `cliente.nome`) no `.env`/`environment` do stack do cliente. O ERP lê essas variáveis em `core/settings.py` (`CP_CLIENTE_ID`/`CP_CLIENTE_NOME`) e `sync_api.cp_tenant.get_current_cp_tenant()` as usa como fonte primária do ID do cliente ao gerar códigos de ativação do SyncAgent (Configurações > Sincronização > Códigos de ativação).

Sem essas variáveis, o ERP cai no fallback `core.PlanoCliente.cp_cliente_id` — que **não** é populado em produção (só o comando de dev `bootstrap_integrated_dev_cliente` escreve nele) — e a tela de ativação bloqueia com *"Configure o ID do cliente no CP em Configurações > Plano..."*.

Clientes provisionados **antes** desta mudança não têm as variáveis: rodar **"Aplicar Configurações"** injeta `CP_CLIENTE_ID`/`CP_CLIENTE_NOME` no serviço `{slug}_web` existente.

**`erp_api_base_url` do `activation:complete` (ERP 0.0.96):** o ERP roda `daphne` atrás do Traefik (entrypoint `web`, porta 80; TLS terminado no Cloudflare). O Traefik reescreve `X-Forwarded-Proto=http`, então `request.build_absolute_uri()` devolvia `http://` — o SyncAgent recusa uma `erp_api_base_url` http de domínio público com `invalid_response`. `sync_api/views.py::_resolve_external_base_url` (ERP 0.0.96) força `https` para qualquer host que não seja localhost/IP privado. `SECURE_PROXY_SSL_HEADER` (0.0.95) sozinho não resolve porque o header chega `http`.

**mTLS:** o instalador do SyncAgent gravava `ErpSecurity:RequireMutualTls=true`; como o ERP não faz mTLS, a sync pós-ativação parava com *"Client certificate is required"*. Corrigir com `"RequireMutualTls": false` no `appsettings.json` do agente (instalador pdv-local ≥ 1.3.2 já usa `false`).

**Erros de ativação:** catálogo completo na seção "Sincronização — ativação do SyncAgent" da página de Ajuda do admin, e no guia canônico `docs/infra/sync-agent-ativacao-troubleshooting.md` do repo `erp`.

### Curadoria de versões do SyncAgent/PDV por cliente

Guia completo: `docs/registry/release-curadoria-versoes-syncagent.md`; verificação automática no GitHub, erros corrigidos e limites aceitos: `docs/registry/release-verificacao-automatica-versoes-syncagent.md` (0.0.64). Resumo:

- **`VersaoAgente`** (`registry/models.py`) — catálogo mestre global de versões do `pdv-local` (`versao`, `download_url`, `sha256`, `erp_minimo`, `ativo`). Populado pelo botão **"🔍 Verificar novas versões no GitHub"** (`registry/github_releases.py`), pela task agendada `task_verificar_versoes_agente_github` (migration `0037`, a cada 30 min — `sync_versoes_from_github(so_novas=True)`: só cadastra versão semver maior que a maior do catálogo, contando as aposentadas — catálogo vazio, só a mais recente — para não trazer release antigo; número digitado errado acima de tudo trava a descoberta até ser corrigido no campo Versão. **Versão não se exclui** (`VersaoAgenteAdmin.has_delete_permission` = False): a rodada recriaria a mais recente como ativa; para retirar, desmarcar `ativo`. Se o envio pós-commit falhar (broker), a versão fica gravada e `upsert_versao_agente` levanta `EnvioNaoEnfileirado` → `envio_falhou` (ERROR no log e na tela; 503 `saved: true` no CI); nada repõe sozinho — reenviar pelo botão Sincronizar Versões dos clientes automáticos e dos que curam a versão. Não desfazer o cadastro nesse caso (corrida com CI/botão; clientes já notificados). Não pôr `robust=True` em `_enfileirar_apos_commit`: engoliria a falha de provisionamento/suspensão/plano em silêncio; nunca faça a rodada agendada com a varredura completa, que regravaria todas as versões e, pelo signal `versao_agente_atualizada`, reenfileiraria o push de todos os clientes automáticos a cada ciclo) ou `python manage.py register_versao_agente`. Os três caminhos passam por `release_api.upsert_versao_agente`, que só grava `ativo=True` ao **criar** — nunca reativa uma versão aposentada (reativar é manual no admin). A varredura não regrava versão igual à do GitHub (cada save dispara o push). O botão é POST com CSRF e exige `add_`+`change_versaoagente`.
- **`Cliente.versoes_permitidas`** (M2M) — curadoria manual: quais versões aquela loja pode escolher no "Atualizar App" do Tray.
- **`Cliente.atualizacao_automatica_agente`** (bool) — quando ligado, **ignora** `versoes_permitidas` e manda o catálogo `ativo=True` inteiro pro ERP do cliente; releases novos entram sozinhos. O dono da loja continua confirmando no "Atualizar App" (a versão mais nova compatível vem pré-selecionada).
- **Atualizar pelo painel** (aba Versões: **⇪ Atualizar** por instalação e **⇪ Atualizar todas**; `/<pk>/atualizar-agente/` GET confirma versão + modo, POST pede; `/<pk>/cancelar-atualizacao-agente/` só POST): `registry/cp_atualizacao_agente.py` faz `POST /v1/cp/agent-update:request|cancel` no ERP (`sync_api/cp_update.py`), que preenche os `SyncInstallation.pending_update_*` entregues no heartbeat. Modo `confirm` (Tray avisa; sem resposta instala em 5 min) ou `auto` (imediata). Versões = as do push (`versoes_disponiveis`, sem as de `erp_minimo` maior que o ERP detectado); se `ha_novidade()`, publica o pacote antes (o ERP só aceita `SyncPackage.allowed`, e `download_url`/`sha256` saem de lá). O pendente volta no `/v1/cp/status` e fica em `InstalacaoAgente.atualizacao_pendente_*` (migration `0038`). Exige `change_cliente`, segredo de integração e cliente fora de migração. Doc: `docs/registry/release-atualizar-syncagent-pelo-cp.md`.
- **Push CP → ERP:** `registry/cp_push.py::SincronizadorVersoes` faz `POST https://{host}/v1/cp/agent-packages:sync` (Bearer `Cliente.integracao_secret`), full-sync. Disparado por: `m2m_changed` em `versoes_permitidas`; `pre_save`/`post_save` no `Cliente` (toggle do modo automático); `post_save` em `VersaoAgente` (mudança no catálogo → clientes que curam essa versão + todos os automáticos). Os signals enfileiram a task só depois do commit (`registry/signals.py::_enfileirar_apos_commit`) — com `.delay()` direto dentro da transação do admin/`update_or_create`, o worker podia ler o estado antigo, `ha_novidade()` dava falso e a versão nova nunca chegava ao ERP; vale para todo signal novo que dispare task. Tudo (inclusive o botão manual) passa pela task Celery `task_sincronizar_versoes_agente(cliente_id, iniciada_por_id=None, com_retry=True)` — o botão manual chama com `com_retry=False` e `iniciada_por_id`. **O push automático só envia se houver novidade** (`SincronizadorVersoes.ha_novidade()`: o pacote difere do último envio `concluida` — versão nova, aposentada/removida ou metadado corrigido); o botão manual sempre envia. **Retenção:** 30 `SincronizacaoVersoesAgente` por cliente (`cp_push.podar_sincronizacoes`, a cada envio; migration `0031` podou o acumulado). O change form do Cliente mostra só as 30 últimas Sincronizações e Atualizações de Versão (`_UltimosRegistrosFormSet`; os Logs de provisionamento não precisam — `MotorProvisionamento._log` usa `get_or_create` por etapa, no máximo 4 linhas) — com centenas de linhas o POST estourava `DATA_UPLOAD_MAX_NUMBER_FIELDS` (`TooManyFieldsSent`).
- **Log da sincronização:** `SincronizadorVersoes` grava `SincronizacaoVersoesAgente.log` linha a linha (`_log()` faz `.update()` a cada linha → "ao vivo"). O admin mostra o log da última sincronização abaixo do botão e faz polling em `registry_cliente_sincronizacao_status` (`_view_status_sincronizacao`) enquanto `status='enviando'`, recarregando ao terminar — mesmo padrão do `lista_backups`. Corpo da resposta do ERP (`synced`/`retired`/`skipped`) e erros HTTP viram linhas em pt-BR no log. Ver `docs/registry/release-log-sincronizacao-versoes.md`.
- Lado ERP: `sync_api/cp_push.py` recebe e reflete em `SyncPackage.allowed`; `sync_api/services.py::get_available_packages` ordena por **semver** (não por `created_at`) e aplica as travas de downgrade/`erp_minimo`.

### Coleta de versões CP ← ERP (`GET /v1/cp/status`) — "Versão Atual" do Cliente

Doc: `docs/registry/versao-atual-clientes.md`. Contraparte de leitura do `cp_push` (que escreve).

- **`registry/cp_pull.py::ColetorVersoes`** — `GET https://{host}/v1/cp/status?cliente_id={id}` (Bearer `Cliente.integracao_secret`, mesmo segredo do push). Grava em `Cliente.versao_erp_detectada` (≠ `versao_erp`, que é a tag alvo do provisionamento), `versoes_detectadas_em`, `deteccao_versoes_erro`, e **reconcilia** (full-sync) as `InstalacaoAgente` do cliente.
- **Lado ERP:** `sync_api/cp_status.py::CpStatusAPIView` (repo `erp`) — devolve `erp_version` (`settings.VERSION`) + lista de `SyncInstallation` (`agent_version`, `last_seen_at`, `connectivity` leve por frescor). Rota fora do `/v1/sync/` (canal interno, não é o contrato produto).
- **ERP antigo (sem a rota):** 404 → `ColetorVersoes` faz fallback pro `GET /health/` público, que só tem a versão do ERP; as instalações ficam indisponíveis até o ERP ser atualizado.
- **SyncAgent × PDV:** o ERP conhece **um** número por instalação (`agent_version`). O painel mostra duas linhas (SyncAgent e PDV Local) com o mesmo valor — `pdv-local` é um artefato único. Uma versão separada do app PDV exigiria o agente reportá-la no heartbeat (mudança em `pdv-local` + `erp`).
- **Disparo:** botão 🔄 no admin (`task_coletar_versoes_cliente`) + task agendada `task_coletar_versoes_todas`. Agendada pela migration `0030` (a cada 30 min; health check a cada 10 min, 15 min a partir da `0033`). **Regra:** toda verificação periódica nova nasce agendada por data migration (`get_or_create` sem duplicar nem reativar o que já existe), nunca "crie à mão no admin" — foi assim que produção ficou sem status/versões atualizando. `task_verificar_saude_cliente` também atualiza `versao_erp_detectada` de graça (lê o corpo de `/health/`).

### Empresa e Estoque iniciais (`CP_CLIENTE_CNPJ` + `seed_cliente_inicial`)

Todo cliente novo precisa de pelo menos uma **Empresa** (Configurações > Empresas) e um **Estoque** (Produtos > Estoque, modelo `produtos.Loja`) para o ERP operar — cadastro de produtos, vendas e caixa dependem de ambos. O `MotorProvisionamento` grava `CP_CLIENTE_CNPJ` (= `cliente.cnpj`) no `.env`/`environment` do stack, junto de `CP_CLIENTE_ID`/`CP_CLIENTE_NOME`. O ERP lê em `core/settings.py` (`CP_CLIENTE_CNPJ`) e o `entrypoint.sh` roda `python manage.py seed_cliente_inicial` logo após as migrations e a criação do superuser:

- Se **não** houver Empresa, cria uma com `razao_social`/`nome_fantasia` = `CP_CLIENTE_NOME` e `cnpj` = `CP_CLIENTE_CNPJ`.
- Se **não** houver Estoque (`Loja`), cria um chamado `"Matriz"` vinculado a essa Empresa.
- Idempotente: com Empresa/Estoque já existentes, não faz nada (roda a cada boot sem efeito colateral).

Requer **ERP ≥ 0.0.104**. Clientes provisionados antes: cadastrar manualmente no ERP **ou** clicar em **"Aplicar Configurações"** (injeta `CP_CLIENTE_CNPJ` no serviço `{slug}_web`) e reiniciar o serviço — o seed roda no próximo boot.

> Ao mexer nisso foi corrigido de passagem um bug pré-existente no grafo de migrations do ERP: a criação de um banco do zero (todo provisionamento de cliente novo roda `migrate` num volume postgres vazio) falhava em `financeiro.0021` com *"column financeiro_condicaopagamento.quantidade_parcelas does not exist"* — nenhum cliente novo era provisionável desde ~jun/2026. Fix no repo `erp`: duas arestas de dependência em `financeiro/migrations/0018_rename_tables_condicao_especie.py` (`vendas.0024` e `dedetizacao.0006`), consistentes com a ordem histórica de aplicação. Detalhes na seção "Migration graph" do `CLAUDE.md` do `erp`.

### Dados iniciais (Planos e Módulos) no boot — nunca `loaddata`

O `entrypoint.sh` roda `manage.py carregar_dados_iniciais` a cada boot do `web`. O comando lê `registry/fixtures/initial_data.json` e **só cria** os `Modulo`/`Plano` ausentes; os existentes não são tocados. Um `Modulo` recém-criado é incluído nos `Plano` existentes que o listam na fixture (fluxo de release de módulo novo). Antes era `loaddata`, que sobrescrevia tudo a cada reinício — os preços editados no admin voltavam para 10/20/30. Consequências: mudar preço/limites de plano existente é pelo admin (a fixture só vale para banco novo); remover um módulo de um plano na fixture não o remove em bancos existentes. Doc: `docs/registry/release-fix-precos-planos-revertidos.md`.

### Relay do callback OAuth do Arpa (`/integracoes/arpa/oauth/callback/`)

`redirect_uri` único do app da Arara Suite no portal do desenvolvedor do Arpa (o portal só aceita uma URL por app; cada cliente tem o ERP num endereço próprio). `registry/arpa_oauth.py::arpa_oauth_callback` lê `state=<cliente>.<nonce>` (`<cliente>` = UUID do `Cliente`, que o ERP recebe como `CP_CLIENTE_ID`, ou o slug), acha o `Cliente` ativo/trial/atualizando e responde 302 para `site_url_cliente(cliente)` + `/arpa/oauth/retorno/` repassando só `code`, `state`, `error`, `error_description`. O CP **não** troca o `code`, não conhece `client_secret` nem tokens e não loga o `code`. Nunca redirecionar para URL vinda da querystring: `state` inválido → 400, slug desconhecido/inativo → 404, ambos com página de erro (`registry/arpa_oauth_erro.html`). Rota pública (sem login), registrada direto em `core/urls.py`. Doc: `docs/registry/arpa-oauth-relay.md`; plano do lado ERP em `docs/modulos/arpa/` do repo `erp`.

### Relay OAuth e credenciais do Google Merchant

O repasse de retorno OAuth é um só, em `registry/oauth_relay.py::repassar_retorno` (Arpa e Google); provedor novo cria uma view fina sobre ele, nunca copia a validação. O app OAuth do Google é da Arara: `GOOGLE_MERCHANT_CLIENT_ID`/`_SECRET` ficam no ambiente do CP e chegam ao ERP só por `provisioning.py::credenciais_integracoes`, para quem tem o módulo `google_merchant` contratado. Nunca exibir nem logar o segredo. Doc: `docs/registry/google-merchant.md`.

### Página de Ajuda do admin

O item "Ajuda" da sidebar (`registry/views.py::admin_ajuda`) é uma view de função simples, registrada em `core/urls.py` por `path()` direta (não é um `ModelAdmin`) e renderiza `registry/templates/registry/admin_ajuda.html` (HTML estático, sem model/DB por trás). O conteúdo é organizado em seções demarcadas por comentários `<!-- ═══ NOME ═══ -->`, usando classes CSS próprias definidas no topo do template (`.ajuda-card`, `.ajuda-table`, `.ajuda-step`, `.ajuda-alert`/`.ajuda-alert-warn`, `.tag-ok`/`.tag-no`/`.tag-warn`). Para documentar uma funcionalidade nova, edite o template diretamente na seção correspondente (ou crie uma nova seção seguindo o mesmo padrão) — não é necessário criar model nem admin.

**Ordem das URLs importa:** `path('admin/ajuda/', ...)` precisa vir **antes** de `path('admin/', admin.site.urls)` em `core/urls.py`. Se ficar depois, o `catch_all_view` do `django.contrib.admin` intercepta `ajuda/` como um sub-path desconhecido do admin e responde 404 antes que a rota específica seja tentada — mesmo com o usuário logado. Esse é um erro fácil de reintroduzir ao reordenar `urlpatterns`.

## Variáveis de ambiente relevantes

| Variável | Padrão | Descrição |
|---|---|---|
| `PROVISIONING_CHECK_HTTP` | `true` | Setar `false` em dev local |
| `CLIENTES_BASE_PATH` | `/opt/clientes` | Diretório base dos stacks por cliente |
| `ERP_DOMAIN` | `ararasuite.com.br` | Domínio base dos subdominios |
| `SAAS_DOMAIN` | `ararasuite.com.br` | Usado na landing para preview de subdomínio |
| `ERP_LATEST_VERSION` | `0.0.22` | Versão do ERP para novos clientes (seed de Empresa/Estoque exige ≥ 0.0.104) |
| `CP_BACKUP_DIR` | `/opt/backups/cp` | Destino dos backups do CLIENTES_BASE_PATH |
| `CP_BACKUP_MANTER` | `7` | Quantos backups do CLIENTES_BASE_PATH retener (task_backup_clientes) |
