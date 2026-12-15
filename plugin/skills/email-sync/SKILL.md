---
name: email-sync
description: Sincroniza atualizações de processos seletivos no Gmail por filtros determinísticos de remetentes ATS e palavras-chave, cruza mensagens com vagas abertas no tracker e aciona IA apenas para e-mails ambíguos.
---

# Skill: email-sync

Sincroniza e-mails recentes relacionados a candidaturas no Gmail e sugere ou aplica transições de status no tracker local.

## Objetivo

Coletar apenas mensagens novas desde o último checkpoint usando filtros determinísticos (remetentes ATS conhecidos e regras de assunto), cruzar com vagas abertas no `SQLite` e reservar o uso de IA exclusivamente para mensagens ambíguas.

## Comandos CLI

```bash
cv-copilot sync-email
cv-copilot list-jobs
cv-copilot sync-sheet
```

## Fluxo de Execução

1. **Coleta e triagem determinística (0 tokens):**
   - Execute `cv-copilot sync-email` para buscar mensagens desde o último checkpoint filtrando domínios ATS conhecidos (`greenhouse.io`, `lever.co`, `gupy.io`, `myworkday.com`, `ashbyhq.com`, `linkedin.com`, entre outros) e palavras-chave de processo seletivo.
2. **Cruzamento com vagas abertas (0 tokens):**
   - Relacione remetente, empresa e assunto às vagas abertas obtidas via `cv-copilot list-jobs` para sugerir transições de status (`Em Análise`, `Teste/Case`, `Entrevista RH`, `Entrevista Técnica`, `Proposta` ou `Rejeitada`).
3. **Classificação semântica sob demanda (apenas ambíguos):**
   - Somente quando uma mensagem passar pelo filtro e não corresponder a nenhuma regra determinística, analise o resumo compacto do e-mail para sugerir a classificação ao usuário.
4. **Atualização da planilha (0 tokens):**
   - Execute `cv-copilot sync-sheet` para refletir `ultimo_email_resumo`, `status` e `ultima_atualizacao` em `data/vagas.xlsx`.

## Saída Esperada

- **Checkpoint de Sincronização:** Intervalo verificado e quantidade de mensagens novas triadas.
- **Atualizações Vinculadas:** Tabela com `job_id`, `empresa`, `assunto/data` (`ultimo_email_resumo`), status anterior e novo status sugerido/aplicado.
- **Mensagens Ambíguas (se houver):** Resumo curto e sugestão de ação aguardando confirmação do usuário.
- **Confirmação de Sync:** Indicação de que `data/vagas.xlsx` foi atualizado com sucesso.

## Guardrails

- **Zero-Token by Default:** Filtros por data, remetente ATS e regras de assunto devem rodar integralmente via CLI `cv-copilot sync-email`; envie à IA apenas resumos compactos de mensagens ambíguas.
- **Credenciais e Privacidade:** Nunca exponha `credentials.json`, `token.json`, senhas de app ou conteúdo sensível de e-mails fora do ambiente local.
- **Segurança nas Transições:** Em caso de dúvida sobre a correspondência entre um e-mail e uma vaga, apresente a sugestão para confirmação antes de alterar o status no funil.
