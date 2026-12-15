---
name: job-daily-check
description: Executa a verificação diária das vagas ativas por HTTP/JSON-LD com fallback para Playwright em perfil persistente, respeitando bloqueios de CAPTCHA e gerando um resumo diário objetivo sem desperdício de tokens.
---

# Skill: job-daily-check

Automatiza a checagem diária de disponibilidade e mudanças de status das vagas ativas no tracker.

## Objetivo

Verificar todas as vagas fora de estados finais (`Rejeitada`, `Encerrada`, `Sem Resposta (Ghosting)`) usando coleta HTTP/JSON-LD determinística primeiro e fallback de navegador quando necessário, gerando o resumo diário (`daily_digest.md`) com 0 tokens sempre que possível.

## Comandos CLI

```bash
cv-copilot check-daily
cv-copilot sync-sheet
cv-copilot list-jobs
```

## Fluxo de Execução

1. **Checagem diária determinística (0 tokens):**
   - Execute `cv-copilot check-daily` para inspecionar cada vaga ativa:
     - Tenta requisição HTTP leve e parsing de `JSON-LD Schema.org/JobPosting`.
     - Detecta encerramento determinístico (`404`/`410`, redirecionamento para home de carreiras ou expressões como *"vaga encerrada"* / *"no longer accepting applications"*).
     - Aciona fallback com Playwright em `data/playwright_profile/` apenas quando a página depender de renderização JavaScript ou sessão autenticada.
2. **Tratamento seguro de bloqueios:**
   - Ao encontrar CAPTCHA, Cloudflare Turnstile ou sessão expirada, interrompa a coleta daquela URL e registre o status `Requer Ação Manual`.
3. **Sincronização e detalhamento (0 tokens):**
   - Execute `cv-copilot sync-sheet` para atualizar `ultima_checagem` e mudanças de status em `data/vagas.xlsx`.
   - Use `cv-copilot list-jobs` caso o usuário solicite filtro adicional por status ou empresa.

## Saída Esperada

- **Resumo Diário (`daily_digest.md`):**
  - Total de vagas verificadas e método usado (`HTTP/JSON-LD` vs. `Playwright`).
  - Vagas encerradas detectadas (diferenciando `Salva` → `Encerrada` de vagas já em `Candidatura Enviada`).
  - Vagas marcadas como `Requer Ação Manual` com o motivo do bloqueio (CAPTCHA, login expirado ou timeout).
  - Lista curta das vagas ativas com próxima ação pendente.

## Guardrails

- **Zero-Token by Default:** Execute toda a checagem HTTP, detecção de encerramento e geração do resumo diário sem consumir tokens de IA.
- **Guardrail de Navegador:** Nunca tente burlar CAPTCHA, Turnstile, desafios anti-bot ou login walls; sinalize `Requer Ação Manual`.
- **Preservação de Histórico:** Se uma vaga já estiver em `Candidatura Enviada`, sinalize o possível encerramento no relatório para avaliação humana antes de descartá-la automaticamente.
