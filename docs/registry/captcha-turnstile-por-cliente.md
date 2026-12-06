# Captcha do site (Cloudflare Turnstile) por cliente

- data: 2026-12-01
- status: **PLANEJADO — não implementado**

O CP vai criar um widget Cloudflare Turnstile por cliente (`ararasuite-<slug>`, com os domínios do cliente)
e enviar a Site Key e a Secret Key ao ERP dele por `POST /v1/cp/site-captcha:sync`.

**A especificação completa e obrigatória fica no repositório do ERP:**
`erp/docs/modulos/ecommerce/captcha-site-chaves-pelo-cp.md` — regras fixas, contrato da rota, campos novos de
`registry.Cliente`, métodos de `registry/cloudflare.py::Api`, módulo `registry/turnstile.py`,
`registry/cp_push.py::SincronizadorCaptcha`, gatilhos (provisionamento, Aplicar Configurações, botão e ação
em massa), testes, ordem de implantação (ERP antes do CP) e critérios de aceite.

Pré-requisito do lado da conta Cloudflare: o token de CP > Configurações > Cloudflare precisa da permissão
**Account > Turnstile > Edit**.

Não implementar a partir deste resumo: seguir o documento do ERP e atualizar os dois quando a entrega for
concluída.
