# Release 1.1.1 — contagem do manifesto da migração sem índice

- data: 2026-12-02
- tipo: PATCH (só correção, sem migration, sem par com ERP/SyncAgent)

## Problema

A migração de cliente entre servidores (`registry/migracao.py`) parou em `conferindo` com:

```
Motivo: Erro inesperado em manifesto_destino: Destino diferente da origem:
tabela public.vendas_venda_corrompida_20261001: 87979 ≠ 93656
```

A tabela é a cópia antiga mantida depois da reconstrução de `vendas_venda` no incidente de corrupção de heap
(ver `erp/docs/padroes/corrupcao-heap-hot-chain-multixact.md`, "Pegadinha 1"). O `count(*)` do manifesto
(`registry/volumes.py::manifesto_banco`) usava Index Only Scan na origem, num índice desatualizado que conta
5.677 linhas a menos (87.979). O `pg_dump` lê o heap por varredura sequencial e o restore recria os índices,
então o destino contava as 93.656 linhas reais. Os dados chegaram certos; a contagem da origem é que mentia.

## Correção

- `registry/volumes.py`: `_psql` aceita `pgoptions` (vira `docker exec -e PGOPTIONS=...`); a query de contagem do
  manifesto roda com `PGOPTIONS_CONTAGEM` (`enable_indexonlyscan`, `enable_indexscan` e `enable_bitmapscan`
  desligados) — origem, destino e reversão leem o heap como o `pg_dump`. As outras consultas não mudam.
- Teste: `registry/tests/test_migracao.py::ManifestoBancoContagemTests`.
- Runbook: `docs/registry/migracao-cliente-entre-servidores.md` §8 ("Destino diferente da origem" só na contagem).

## Implantação

Só o CP. Depois do deploy, conferir que a migração que falhou ficou em `revertida` (falha antes do ponto sem
volta) e rodar a migração de novo — o manifesto da origem passa a sair com 93.656.

Testes: `manage.py test registry` (608 OK, 1 skip).
