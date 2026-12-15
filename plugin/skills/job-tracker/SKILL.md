---
name: job-tracker
description: Administra o funil de vagas no SQLite e na planilha local vagas.xlsx, permite cadastrar e listar candidaturas, sincronizar alterações bidirecionalmente e auditar currículos existentes (.docx ou .pdf) contra uma vaga.
---

# Skill: job-tracker

Centraliza o gerenciamento do pipeline de candidaturas (`SQLite` ↔ `vagas.xlsx`) e a auditoria determinística de currículos existentes.

## Objetivo

Operar consultas, cadastros, atualizações de status, sincronização de planilha e auditoria ATS de currículos já existentes priorizando 100% a CLI determinística (`0 tokens`).

## Comandos CLI

```bash
cv-copilot init
cv-copilot add-job --url "<URL_DA_VAGA>"
cv-copilot list-jobs
cv-copilot sync-sheet
cv-copilot audit-cv --job-id "<JOB_ID>" --resume "applications/<PASTA_VAGA>/curriculo.pdf"
```

## Fluxo de Execução

1. **Inicialização e diagnóstico (0 tokens):**
   - Caso `data/tracker.db` ou `data/vagas.xlsx` ainda não existam, execute `cv-copilot init`.
2. **Cadastro e listagem de vagas (0 tokens):**
   - Para cadastrar uma nova oportunidade, utilize `cv-copilot add-job`.
   - Para consultar o funil atual por status, empresa ou plataforma, utilize `cv-copilot list-jobs`.
3. **Sincronização `SQLite` ↔ `vagas.xlsx` (0 tokens):**
   - Sempre que houver edição manual na planilha ou atualização via CLI, execute `cv-copilot sync-sheet` para consolidar os estados sem sobrescrever observações manuais.
4. **Auditoria de currículos existentes (0 tokens):**
   - Quando o usuário fornecer uma vaga e um ou mais currículos (`.docx`/`.pdf`), execute `cv-copilot audit-cv` para calcular a compatibilidade ATS, apontar palavras-chave ausentes e recomendar qual versão enviar.

## Saída Esperada

- **Tabela do Funil:** Lista resumida com `id`, `empresa`, `cargo`, `status`, `score_ats`, `ultima_atualizacao` e `proxima_acao`.
- **Status da Sincronização:** Contagem de registros sincronizados entre `data/tracker.db` e `data/vagas.xlsx` (e eventuais conflitos preservados).
- **Relatório de Auditoria (quando solicitado):** Ranking das versões de currículo avaliadas, score ATS de cada arquivo, termos ausentes e recomendação objetiva de uso.

## Guardrails

- **Zero-Token by Default:** Todas as operações de CRUD, sync de planilha e auditoria lexical devem rodar via CLI `cv-copilot` sem acionar o modelo de linguagem.
- **Integridade da Planilha:** Nunca edite `data/tracker.db` manualmente nem sobrescreva `observacoes` do usuário fora do fluxo de `cv-copilot sync-sheet`.
- **Privacidade:** Mantenha `data/tracker.db` e `data/vagas.xlsx` sempre em caminhos relativos locais e fora do controle de versão.
