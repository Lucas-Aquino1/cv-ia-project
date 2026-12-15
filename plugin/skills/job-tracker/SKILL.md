---
name: job-tracker
description: Administra o funil de vagas no SQLite e na planilha local vagas.xlsx, permite cadastrar e listar candidaturas, sincronizar alterações bidirecionalmente e auditar currículos existentes (.docx ou .pdf) contra uma vaga.
---

# Skill: job-tracker

Centraliza o gerenciamento do pipeline de candidaturas (`SQLite` ↔ `vagas.xlsx`) e a auditoria determinística de currículos existentes.

## Objetivo

Operar consultas, cadastros, atualizações de status, sincronização de planilha e auditoria ATS de currículos já existentes priorizando 100% a CLI determinística (`0 tokens`).

## Fluxo de Execução

1. **Inicialização e diagnóstico (0 tokens):**
   - Caso o banco `data/tracker.db` ou a planilha `data/vagas.xlsx` ainda não existam, execute `cv-copilot init`.
2. **Cadastro e listagem de vagas (0 tokens):**
   - Para cadastrar uma nova oportunidade, utilize `cv-copilot add-job`.
   - Para consultar o funil atual por status, empresa ou plataforma, utilize `cv-copilot list-jobs`.
3. **Sincronização `SQLite` ↔ `vagas.xlsx` (0 tokens):**
   - Sempre que houver edição manual na planilha ou atualização via CLI, execute `cv-copilot sync-sheet` para consolidar os estados sem sobrescrever observações manuais.
4. **Auditoria de currículos existentes (0 tokens):**
   - Quando o usuário fornecer uma vaga e um ou mais currículos (`.docx`/`.pdf`), execute `cv-copilot audit-cv` para calcular a compatibilidade ATS, apontar palavras-chave ausentes e recomendar qual versão enviar.
