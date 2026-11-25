# Release: verificação automática das versões novas do SyncAgent

- data: 2026-11-25
- responsavel: James Flavio
- status: implementado; suite completa do CP verde (585 testes, 1 pulado)
- versao CP: `0.0.64`
- apps: `registry`, `landing`

---

## 1. Problema
O catálogo de versões do SyncAgent/PDV (`VersaoAgente`, Clientes > Versões do Agente) só recebia um
release novo do `pdv-local` quando alguém clicava em **"🔍 Verificar novas versões no GitHub"**. Até
esse clique, a versão não chegava aos clientes com **atualização automática**.

A revisão da mudança achou também erros antigos no mesmo caminho. O mais grave: uma versão nova
podia não chegar ao ERP dos clientes mesmo depois de cadastrada (seção 3).

## 2. O que mudou: verificação automática
- **Task `registry.tasks.task_verificar_versoes_agente_github`**, agendada a cada **30 minutos** pela
  migration `0037_agenda_versoes_agente_github` (Tarefa Periódica "Novas versões do SyncAgent
  (GitHub)"). A migration segue a regra do CP: cria só se não existir tarefa para a mesma task, não
  reativa uma tarefa desligada de propósito e tolera um intervalo "30 minutos" duplicado.
- **Só versões novas** (`sync_versoes_from_github(so_novas=True)`): cadastra apenas release com
  versão **maior** que a maior do catálogo, contando as aposentadas. Com o catálogo vazio, só o
  release mais recente. Não toca nem baixa nada dos demais. Assim um release antigo nunca cadastrado
  não entra sozinho como ativo, e uma versão já cadastrada nunca é alterada nem reativada.
- **Pacote certo:** o `.zip` e o `.sha256` são buscados pelo nome exato
  (`pdv-local-vX.Y.Z.zip`). Release antigo com outro nome é aceito quando tem um único `.zip`. Pacote
  com upload ainda em andamento conta como ausente e é tentado na rodada seguinte.
- **Clientes:** os com atualização automática recebem a versão nova logo após o cadastro (signal
  `versao_agente_atualizada`). Os de curadoria manual continuam dependendo de permitir a versão no
  cliente.
- **Tela e Ajuda:** a tela Versões do Agente e a Ajuda do admin explicam a verificação automática.

## 3. Erros corrigidos no caminho
1. **Envio para o ERP antes da gravação ser confirmada** (já existia). Os signals do CP chamavam
   `.delay()` dentro da transação do admin ou do `update_or_create`. Se o worker pegasse a task antes
   do commit, lia o estado antigo:
   - o envio de versões era descartado como "sem novidade" e a versão nunca chegava ao ERP;
   - o envio do plano mandava o snapshot velho;
   - o provisionamento podia não achar o cliente.

   Agora todo signal enfileira por `registry/signals.py::_enfileirar_apos_commit` (`on_commit`).
2. **Cadastro pela landing provisionando sem os módulos do plano** (já existia).
   `landing/views.py::cadastro` criava o cliente e só depois gravava `modulos_ativos`, fora de
   transação; o provisionamento caía no padrão `financeiro,tarefas`. Agora as duas gravações ficam
   numa transação só.
3. **Botão reativava versões aposentadas** (já existia). `upsert_versao_agente` gravava `ativo=True`
   sempre. Agora só na criação (`create_defaults`); vale também para o CI e para o comando
   `register_versao_agente`.
4. **Botão regravava as 30 versões a cada clique** (já existia), mostrando todas como "atualizadas" e
   enfileirando envios para os clientes. Agora versão igual à do GitHub não é regravada; as notas são
   comparadas nos mesmos 2.000 caracteres que o botão grava.
5. **Botão gravava por GET e sem checar permissão** (já existia). Agora é formulário POST com CSRF,
   exige permissão de adicionar e alterar Versões do Agente e só aparece para quem as tem. Um GET
   (link antigo) volta para a lista com um aviso.
6. **Exclusão de versão bloqueada.** Excluir a versão mais recente faria a verificação automática
   cadastrá-la de novo como ativa, e a exclusão apagava em silêncio a curadoria dos clientes. Para
   retirar uma versão, desmarque **Ativo**.
7. **Dependências:** `requirements.txt` passou a exigir `django>=5.0` (por causa do
   `create_defaults`) e `django-celery-beat>=2.9`.

## 4. Limites conhecidos (aceitos e documentados)
- **Redis fora do ar no instante do envio:** a versão fica gravada e `upsert_versao_agente` levanta
  `EnvioNaoEnfileirado`. Ela aparece em `envio_falhou` (ERROR no log e na tela), e o endpoint do CI
  responde `503` com `saved: true`. **Nada repõe esse envio sozinho:** reenvie pelo botão
  **Sincronizar Versões** nos clientes automáticos e nos que curam a versão. O mesmo vale para os
  outros signals (provisionamento, suspensão, plano): com o Redis fora, o save é gravado e a task
  não é enfileirada; o botão de cada ação repõe.

  Três tentativas de repor sozinho foram descartadas porque criaram erros piores:
  - `robust=True` engolia as falhas em silêncio;
  - a reconciliação a cada rodada mandava envio a ERPs que sempre falham;
  - desfazer o cadastro podia apagar uma versão gravada pelo CI no mesmo instante.
- **Release intermediário:** se o pacote dele termina de subir depois de um release maior ser
  cadastrado, ele fica de fora (WARNING no log) e precisa ser cadastrado pelo botão.
- **Número digitado errado e acima de todos** (ex.: `1.60.0` no lugar de `1.6.0`): trava a
  verificação automática até alguém corrigir o campo **Versão** dele no admin.
- **Release acima do catálogo com pacote quebrado** gera o mesmo WARNING a cada rodada, até ser
  corrigido.
- **Vários releases na mesma rodada:** um cliente pode receber o mesmo pacote mais de uma vez, sem
  efeito colateral, porque cada envio é a lista completa.

## 5. Verificação
- **Testes novos ou ajustados:**
  - `registry/tests/test_github_releases.py`: rodada agendada, piso, catálogo vazio, número errado,
    pacote subindo, nome exato, notas longas, botão POST/permissão, exclusão bloqueada e migration
    (agendar, tolerar intervalo duplicado, não reativar, reverter).
  - `registry/tests/test_envio_nao_enfileirado.py`: falha do broker com commit real
    (`TransactionTestCase`).
  - `registry/tests/test_cp_push.py`: os signals só enfileiram depois do commit, inclusive pela
    curadoria (M2M).
  - `registry/tests/test_release_api.py`: o upsert não reativa versão aposentada.
  - `landing/tests.py` (primeiro teste da landing): o provisionamento já vê os módulos do plano.
- **Suíte completa do CP:** verde, 585 testes, 1 pulado. O teste
  `test_backup_playwright...test_pagina_do_cliente_e_dividida_em_abas` falhou uma vez numa rodada
  lenta da máquina; passou isolado três vezes e em todas as suítes seguintes. Não testa nada desta
  mudança.
- **Migration no banco de dev:** aplicada, revertida e aplicada de novo, sem erro.
- **API real do GitHub,** com a transação desfeita no fim:
  - catálogo vazio → só a `1.6.58`;
  - com a `1.6.57` no catálogo → só a `1.6.58`;
  - segunda rodada → nada criado nem alterado.

  Os 36 releases reais do `pdv-local` seguem o padrão `vX.Y.Z`, cada um com um único
  `pdv-local-vX.Y.Z.zip`.
- **Sete revisões de código independentes**, até sobrarem só os limites da seção 4.

## 6. Deploy
- **Publicação:** script `.claude/skills/cp-release-docker/scripts/release_docker.ps1` (imagem
  `emporioautomacao/ararasuite-cp:0.0.64` e `:latest`). Atualizar pelo painel (Configurações >
  Verificar Atualizações).
- **Tem migration** (`0037`, roda no boot do `web`). Ajustar `CP_VERSION` no stack do Portainer
  depois.
- **Serviço `beat`:** precisa estar no ar, porque é ele que dispara a tarefa a cada 30 minutos.
- **`GITHUB_TOKEN`:** opcional enquanto o `pdv-local` for público. Sem token, o limite de 60
  chamadas por hora comporta a rodada a cada 30 minutos.

## 7. Depois do deploy
- **Tarefa agendada:** conferir em Agendamentos > Tarefas Periódicas que "Novas versões do
  SyncAgent (GitHub)" está ativa, a cada 30 minutos.
- **Primeira rodada:** em até 30 minutos, versões maiores que a maior do catálogo entram sozinhas.
  Procurar no log do worker por `Versoes novas do SyncAgent cadastradas` (sucesso), `Release v...
  do SyncAgent:` (WARNING) e `gravada no catalogo, mas o envio` (ERROR).
- **Cliente automático sem a versão nova:** clicar em **Sincronizar Versões** no cliente e ler o log
  da sincronização.
