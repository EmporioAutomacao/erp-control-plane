# Versionamento semântico dos releases do CP

A partir de 2026-11-25, a `VERSION` do CP (`core/settings.py`) segue `MAJOR.MINOR.PATCH`, igual ao
contrato `sync`, ao SyncAgent e ao ERP. Até a `0.0.64` o release só somava 1 no último número.

## Regra

- **MAJOR**: mudança incompatível: exige ação manual na implantação (env nova obrigatória no stack,
  passo manual no Portainer), remove ou renomeia algo que o ERP ou o SyncAgent usam, ou cria ordem
  obrigatória de implantação com o ERP/SyncAgent que quebra quem não seguir.
- **MINOR**: recurso novo compatível: tela, campo, task, endpoint, migration aditiva. Zera o PATCH.
  Recurso e correção no mesmo release = MINOR.
- **PATCH**: só correção.

O próximo release sai **`1.0.0`** (`-Bump major`).

## Script de release

`.claude/skills/cp-release-docker/scripts/release_docker.ps1` (local, fora do git pelo `.gitignore`):

- `-Bump major|minor|patch` calcula a versão a partir da `VERSION` atual;
- `-CreateNewVersion` sem `-Bump` é recusado;
- `-NewVersion X.Y.Z` precisa ter três números e ser maior que a atual;
- no modo interativo, `N` pergunta o tipo de mudança.

Teste sem efeito: `-DryRun -Bump major` mostra `0.0.64 -> 1.0.0` sem alterar o `settings.py`.

Mensagem de commit com aspas ou várias linhas quebra o `powershell -File`: gravar a `VERSION`, commitar
com `git commit -F` e rodar o script com `-KeepCurrentVersion -SkipCommit`. Depois do deploy, ajustar o
`CP_VERSION` no stack do Portainer como antes.

## CHANGELOG.md

Cada release acrescenta uma entrada no topo do `CHANGELOG.md` da raiz (o que mudou em 2 a 5 linhas, a
ordem de implantação quando houver par com ERP/SyncAgent e o link da doc `docs/registry/release-*.md`),
no mesmo commit da documentação.

## Comparações de versão

Nada precisou mudar: `registry/versoes.py` (`eh_semver`, `maior`) compara a tupla de inteiros, então a
trava anti-downgrade e o "Verificar Atualizações" tratam `1.0.0` como maior que `0.0.64` (e que o ERP
`0.0.170`).
