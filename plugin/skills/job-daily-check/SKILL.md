---
name: job-daily-check
description: Executa a verificação diária das vagas ativas por HTTP/JSON-LD com fallback para Playwright em perfil persistente, respeitando bloqueios de CAPTCHA e gerando um resumo diário objetivo sem desperdício de tokens.
---

# Skill: job-daily-check

Automatiza a checagem diária de disponibilidade e mudanças de status das vagas ativas no tracker.

## Objetivo

Verificar todas as vagas fora de estados finais (`Rejeitada`, `Encerrada`, `Sem Resposta (Ghosting)`) usando coleta HTTP/JSON-LD determinística primeiro e fallback de navegador quando necessário, gerando o resumo diário (`daily_digest.md`) com 0 tokens sempre que possível.

## Fluxo de Execução

1. **Checagem diária determinística (0 tokens):**
   - Execute `cv-copilot check-daily` para inspecionar cada vaga ativa:
     - Tenta requisição HTTP leve e parsing de `JSON-LD Schema.org/JobPosting`.
     - Detecta encerramento determinístico (`404`/`410`, redirecionamento para home de carreiras ou expressões como *"vaga encerrada"* / *"no longer accepting applications"*).
     - Aciona fallback com Playwright em `data/playwright_profile/` apenas quando a página depender de renderização JavaScript ou sessão autenticada.
2. **Tratamento seguro de bloqueios:**
   - Ao encontrar CAPTCHA, Cloudflare Turnstile ou sessão expirada, nunca tente burlar: registre o status `Requer Ação Manual` para a vaga.
3. **Sincronização e resumo (0 tokens):**
   - Atualize a planilha com `cv-copilot sync-sheet` e liste o estado consolidado com `cv-copilot list-jobs` quando o usuário pedir detalhamento adicional.
   - Apresente o resumo diário com vagas encerradas, vagas que requerem ação manual e oportunidades ainda ativas.
