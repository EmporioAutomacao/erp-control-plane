# Release 1.7.0 — módulo Melhor Envio no catálogo

- data: 2026-12-19
- tipo: MINOR (item novo no catálogo, migration de dados aditiva)
- par no ERP: 1.28.0 (integração com o Melhor Envio), ordem livre

## O que muda

- Novo `registry.Modulo` `melhor_envio` ("Melhor Envio"). No ERP ele libera o bloco de etiquetas do orçamento e da venda: cotar, enviar ao carrinho do Melhor Envio, comprar com saldo, gerar, imprimir, rastrear e cancelar. Libera também a lista Vendas > Envios.
- A cotação de frete no carrinho do site **não** depende do módulo, só da conexão Melhor Envio ativa no ERP.
- O módulo é criado pela migration `registry/0043_modulo_melhor_envio` nos CPs já instalados (`get_or_create`; desfazer não apaga) e pelo `registry/fixtures/initial_data.json` nas instalações novas.
- Não entra em nenhum plano: é contratado à parte, nos módulos do cliente. O "Sincronizar Plano" leva o módulo ao ERP (`/v1/cp/plano:sync`).

## Implantação

- A ordem com o ERP é livre. Liberar `melhor_envio` para um cliente com ERP anterior à 1.28.0 não tem efeito.
- Depois de publicar, incluir o módulo nos clientes que vão emitir etiquetas e clicar em "Sincronizar Plano".
