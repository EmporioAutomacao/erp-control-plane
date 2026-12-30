# Versão disponível do ERP no cadastro do cliente

- **CP:** 1.5.0; correção de autenticação em 1.5.1
- **Data:** 2026-12-11
- **Implantação:** somente o CP; sem migration e sem dependência de versão nova do ERP ou SyncAgent.

Na seção **Versão Atual** do cliente, a linha do ERP mostra a versão em execução,
o alvo configurado e a versão mais recente disponível. A versão disponível é a maior
tag numérica `X.Y.Z` publicada para `emporioautomacao/ararasuite-erp` no Docker Hub;
tags como `latest` não entram na comparação. A consulta não altera o alvo nem inicia uma atualização.

Desde o CP 1.6.0, usuários com permissão de alteração veem **Atualizar** ao lado da versão
disponível quando ela é maior que a versão detectada. Após confirmação, o CP consulta novamente
o Docker Hub, aplica a trava anti-downgrade e enfileira `task_atualizar_versao`. O histórico
de atualizações do cliente registra o resultado; o worker Celery precisa estar em execução.
O alvo é alterado pelo fluxo existente quando a atualização é concluída. Caso a versão em
execução seja desconhecida, verifique as versões antes de atualizar. Pedidos repetidos são
limitados pelo cache por cinco minutos.

Desde o CP 1.10.1, a atualização só fica **Concluída** quando o `/health/` público do cliente responde com a versão nova
(`migracao.health_publico`, até 5 minutos). Antes, qualquer resposta 200 bastava, inclusive a da versão antiga.
Até lá, o cron e o MCP continuam na versão anterior e o alvo não muda. Se o prazo acabar, o histórico registra
**Erro** com a última resposta recebida e a tarefa tenta de novo (até 2 vezes, cada uma com sua linha).
Não vale para cliente fora do ar nem com `PROVISIONING_CHECK_HTTP=false`.

Desde o CP 1.10.2 o **Re-provisionar** e o provisionamento seguem a mesma regra (`MotorProvisionamento._aguardar_versao`):
o cliente só volta a **Ativo** com a versão pedida no ar. Se o prazo acabar, a etapa `subir_stack` do log registra o motivo,
o status vira **Erro no Provisionamento** e a tarefa tenta de novo (até 3 vezes). Na primeira implantação com `latest` não há número
para comparar, e basta o 200.

O navegador consulta o CP em segundo plano ao abrir a página. O CP consulta o Docker Hub
e guarda resultados bem-sucedidos no cache por 60 segundos. Se não conseguir obter uma
versão, a tela informa que não foi possível verificar. A data de verificação das versões
em execução e o botão **Verificar versões agora** continuam relacionados à coleta do cliente,
independente da consulta ao Docker Hub.

Desde a versão 1.5.1 a consulta usa as credenciais de `docker login` em
`/root/.docker/config.json`, montado no serviço web pelo stack de produção. Se não houver
credenciais nesse arquivo, usa o usuário e token configurados em **Verificar Atualizações**.
O usuário precisa ter acesso de leitura ao repositório privado do ERP. A consulta ainda
falhará caso nenhuma das credenciais disponíveis tenha esse acesso.

## Correção e aplicação em produção

Na versão 1.5.0 a consulta era anônima e falhava porque a imagem do ERP é privada;
a tela mostrava **"disponível: não foi possível verificar"**. A versão 1.5.1 foi
publicada no Docker Hub com as tags `1.5.1` e `latest` e corrige a autenticação.

Para aplicar, acesse **Configurações → Verificar Atualizações** no CP e atualize para
`1.5.1` ou uma versão posterior. A publicação da imagem não atualiza os serviços por
si só; a implantação em produção e o resultado da consulta não foram confirmados nesta
sessão. Depois de atualizar, abra o cadastro do cliente e confira a linha ERP. Se a
consulta continuar falhando, verifique se as credenciais disponíveis ao serviço web
têm permissão de leitura no repositório do ERP e se o servidor alcança o Docker Hub.
Veja também o aviso sobre `CP_VERSION` no stack em `release-verificar-atualizacoes.md`.

Validação: `python manage.py test registry.tests.test_cp_pull.AdminViewTests` cobre a
presença do campo, a seleção numérica da versão, o cache, a falha de consulta e o uso
das credenciais Docker. Os seis testes passaram com SQLite; a conexão PostgreSQL local
não estava disponível para essa execução.
