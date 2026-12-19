# CP 1.8.0 — módulos Tabela de frete e Pagamentos online

- data: 2026-12-19
- tipo: MINOR (dois módulos novos no catálogo, migrations aditivas)
- par com o ERP: `frete_tabela` com o ERP 1.29.0 (ordem livre). `pagamentos` com o app `pagamentos` do ERP, que
  ainda não saiu em release.

## O que muda

| Módulo | Migration | Efeito no ERP |
|---|---|---|
| `frete_tabela` (Tabela de frete) | `registry/0045_modulo_frete_tabela` | Vendas > Tabelas de frete e a cotação pela tabela própria no carrinho, na página do produto e no orçamento/venda (ERP >= 1.29.0). Sem o módulo, a tabela não aparece nem cota. |
| `pagamentos` (Pagamentos online) | `registry/0044_modulo_pagamentos` | Mercado Pago no site. Só terá efeito quando o app `pagamentos` do ERP sair em release; até lá ligar o módulo não muda nada. |

As duas migrations só criam o módulo (`get_or_create`, desfazer não apaga). O `initial_data.json` ganhou os dois
para instalações novas. Ficam fora dos planos (contratados à parte, preço 0).

## Implantação

1. Atualizar o CP para 1.8.0 (a migration roda sozinha).
2. Para usar a tabela de frete num cliente: ERP 1.29.0 no cliente, ligar `frete_tabela` em Módulos do Cliente e
   clicar em "Sincronizar Plano".
