# Versão disponível do ERP no cadastro do cliente

- **CP:** 1.5.0
- **Data:** 2026-12-11
- **Implantação:** somente o CP; sem migration e sem dependência de versão nova do ERP ou SyncAgent.

Na seção **Versão Atual** do cliente, a linha do ERP mostra a versão em execução,
o alvo configurado e a versão mais recente disponível. A versão disponível é a maior
tag numérica `X.Y.Z` publicada para `emporioautomacao/ararasuite-erp` no Docker Hub;
tags como `latest` não entram na comparação. Ela não altera o alvo nem inicia uma atualização.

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

Validação: `python manage.py test registry.tests.test_cp_pull.AdminViewTests` cobre a
presença do campo, a seleção numérica da versão, o cache e a falha de consulta.
