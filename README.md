# CV Copilot — Gestão de Vagas & Adaptação Inteligente de Currículos

[![CI](https://github.com/Lucas-Aquino1/cv-ia-project/actions/workflows/ci.yml/badge.svg)](https://github.com/Lucas-Aquino1/cv-ia-project/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)
![Ruff](https://img.shields.io/badge/linter-ruff-D7FF64.svg)
![Pytest](https://img.shields.io/badge/tests-173%20passed%20%7C%2088%25%20cov-brightgreen.svg)
![Zero-Token by Default](https://img.shields.io/badge/architecture-Zero--Token%20by%20Default-0A66C2.svg)

**CV Copilot** é um ecossistema em Python projetado sob o princípio **Zero-Token by Default** para administrar candidaturas em planilha local (`SQLite` ↔ `vagas.xlsx`), extrair metadados de vagas, calcular aderência ATS lexical, adaptar currículos `.docx`/`.pdf` com validação estrita anti-alucinação e monitorar atualizações diárias em portais e no Gmail.

> **Evolução em 2 Fases sobre o mesmo núcleo Python (`src/cv_copilot`):**
> 1. **Fase 1 (Pronta — Dev / IDE):** CLI determinística (`cv-copilot`) + Plugin do Antigravity (`plugin/skills/`) + agendamento diário no Windows Task Scheduler.
> 2. **Fase 2 (Planejada — Usuário Final):** Aplicativo Web local empacotado (FastAPI + UI Web) com configuração guiada do **Gemini Free Tier**.

---

## Como Funciona (Arquitetura)

Tudo o que é parametrizável roda localmente com **0 tokens**. A IA (plugável, padrão **Gemini Free Tier** via `google-genai`) só entra como camada semântica cirúrgica recebendo payloads compactos em JSON e sem dados pessoais (PII).

```mermaid
flowchart LR
    A["URL / HTML da Vaga"] --> B["Scraper Híbrido (0 tokens)<br/>HTTP + JSON-LD -> Playwright"]
    C["Gmail (IMAP / API)"] --> D["Regras ATS (0 tokens)<br/>Domínios + Palavras-chave"]

    B --> E["Core Tracker<br/>SQLite <-> vagas.xlsx"]
    D --> E
    B --> F["Motor de Currículo (0 tokens)<br/>ATS Matcher + docxtpl -> PDF"]

    F -- "Payload compacto sem PII" --> G["Adaptador IA Plugável<br/>Gemini Free Tier (google-genai)"]
    D -- "Apenas e-mails ambíguos" --> G
    G -- "validate_cv_patch<br/>(Anti-Alucinação)" --> F

    E --> H["data/vagas.xlsx<br/>data/daily_digest.md"]
    F --> I["Curriculo_*.docx / .pdf"]
```

### Separação Estrita: Sem IA vs. Com IA

| Camada | Custo em Tokens | Responsabilidades |
| :--- | :---: | :--- |
| **Determinística (`core`, `scraper`, `resume`, `email_sync`)** | **0 tokens** | CRUD SQLite + deduplicação de URL, sync bidirecional `vagas.xlsx`, extração HTTP/JSON-LD + fallback Playwright, Score ATS lexical com `config/synonyms.yaml`, validação anti-alucinação (`validate_cv_patch`), render `.docx` (`docxtpl`) → `.pdf`, triagem de e-mails ATS, `daily_digest.md` e agendamento diário. |
| **Semântica Opcional (`ai`)** | **Mínimo** | Adaptação cirúrgica de `cv_patch.json` (`tailor-cv`), classificação de e-mails ambíguos (`sync-email --use-ai`) e extração de vagas coladas sem estrutura. |

### Guardrails de Segurança e Confiabilidade
- **Anti-Alucinação Obrigatória:** `validate_cv_patch` rejeita com `HallucinationError` qualquer patch que invente `experience_id`, `bullet_id`, empresa, cargo, período ou habilidade ausente no `master_profile`.
- **Navegador Seguro (Anti-Bot):** o fallback Playwright usa perfil persistente local e **nunca tenta burlar** login walls, CAPTCHA ou Cloudflare Turnstile — aborta imediatamente marcando `Requer Ação Manual`.
- **Zero PII na IA:** `build_compact_tailor_payload` remove nome, e-mail, links pessoais e localização antes de enviar o contexto ao modelo, e usa `store=False` na Interactions API.

---

## Início Rápido (Quickstart)

### 1. Clonar e criar ambiente virtual

No **Windows PowerShell** (recomenda-se criar o venv fora de pastas sincronizadas em nuvem):

```powershell
git clone https://github.com/Lucas-Aquino1/cv-ia-project.git
cd cv-ia-project

python -m venv "$HOME\.venvs\cv-copilot"
& "$HOME\.venvs\cv-copilot\Scripts\pip.exe" install -e ".[dev]"

# Opcional: instalar Chromium apenas se usar fallback Playwright em SPAs (Gupy/Workday)
& "$HOME\.venvs\cv-copilot\Scripts\playwright.exe" install chromium
```

No **Linux / macOS**:

```bash
git clone https://github.com/Lucas-Aquino1/cv-ia-project.git
cd cv-ia-project

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Preparar arquivos locais (ignorados pelo Git)

```powershell
Copy-Item config\config.example.yaml config\config.yaml
Copy-Item profiles\master_profile.example.yaml profiles\master_profile.pt.yaml
```

Variáveis de ambiente opcionais (apenas se usar IA ou sincronização de e-mail):
- `GEMINI_API_KEY`: chave do Google AI Studio para `tailor-cv` e `sync-email --use-ai`.
- `GMAIL_IMAP_USER` e `GMAIL_APP_PASSWORD`: credenciais IMAP com Senha de App para `sync-email`.

### 3. Primeiro fluxo completo

```bash
# 1. Inicializar SQLite (data/tracker.db) e planilha (data/vagas.xlsx)
cv-copilot init

# 2. Cadastrar uma vaga via URL (ou --html-file offline)
cv-copilot add-job --url "https://boards.greenhouse.io/empresa/jobs/12345"

# 3. Calcular Score ATS lexical (0 tokens)
cv-copilot match-ats --job-id JOB-001

# 4. Gerar cv_patch.json validado via IA (revisão antes de renderizar; use --auto para gerar direto)
cv-copilot tailor-cv --job-id JOB-001

# 5. Renderizar .docx e .pdf após aprovar o patch
cv-copilot render-cv --job-id JOB-001 --patch "applications/JOB-001-.../cv_patch.json"

# 6. Rodar checagem diária de vagas ativas e gerar data/daily_digest.md
cv-copilot check-daily
```

---

## Referência dos Comandos da CLI

Todos os subcomandos aceitam `--config <caminho>` e `--json` para integração com scripts e agentes.

| Comando | Finalidade | Usa IA? |
| :--- | :--- | :---: |
| `cv-copilot doctor` | Verifica versão do Python, Git, Word e LibreOffice no ambiente local. | Não (0 tokens) |
| `cv-copilot init` | Cria `data/tracker.db`, `data/vagas.xlsx` e o diretório `applications/`. | Não (0 tokens) |
| `cv-copilot add-job` | Extrai metadados de uma vaga (`--url` ou `--html-file`), salva `job_snapshot.json` e registra no tracker. | Não (0 tokens) |
| `cv-copilot list-jobs` | Lista vagas com filtros `--status` e `--active-only`. | Não (0 tokens) |
| `cv-copilot sync-sheet` | Sincroniza bidirecionalmente `SQLite ↔ vagas.xlsx` preservando edições manuais e criando backup `.bak`. | Não (0 tokens) |
| `cv-copilot match-ats` | Calcula Score ATS lexical (`0–100`) com `config/synonyms.yaml` e gera `ats_report.json`. | Não (0 tokens) |
| `cv-copilot render-cv` | Valida `cv_patch.json` contra alucinações e gera `.docx` (`docxtpl`) + `.pdf`. | Não (0 tokens) |
| `cv-copilot audit-cv` | Audita um ou mais currículos existentes (`.docx`/`.pdf`) contra uma vaga e ranqueia a aderência. | Não (0 tokens) |
| `cv-copilot tailor-cv` | Gera `cv_patch.json` compacto via Gemini Free Tier validado por `validate_cv_patch` (com revisão ou `--auto`). | Sim (mínimo) |
| `cv-copilot sync-email` | Triagem incremental de e-mails ATS (IMAP / Gmail API) com checkpoint e `--dry-run`. | Opcional (`--use-ai`) |
| `cv-copilot check-daily` | Verifica vagas ativas (HTTP → fallback Playwright), preserva aplicadas e gera `data/daily_digest.md`. | Não (0 tokens) |

---

## Plugin do Antigravity & Agendamento Diário

- **Plugin Antigravity (`plugin/`):** manifesto em [plugin/plugin.json](plugin/plugin.json), guardrails em [plugin/rules/AGENTS.md](plugin/rules/AGENTS.md) e 4 skills especializadas (`job-tailor-cv`, `job-tracker`, `job-daily-check`, `email-sync`), todas validadas automaticamente por testes de contrato contra `build_parser()`.
- **Windows Task Scheduler:** script pronto em [scripts/register_daily_task.ps1](scripts/register_daily_task.ps1) e passo a passo completo em [docs/windows_task_scheduler.md](docs/windows_task_scheduler.md).

---

## Estrutura do Repositório

```text
cv-ia-project/
├── .github/workflows/ci.yml      # CI: Ruff lint/format + Pytest com cobertura
├── config/
│   ├── config.example.yaml       # Modelo de configuração (versionado)
│   └── synonyms.yaml             # Dicionário determinístico de sinônimos ATS
├── docs/
│   └── windows_task_scheduler.md # Guia de agendamento diário no Windows
├── plugin/
│   ├── plugin.json               # Manifesto do plugin Antigravity
│   ├── rules/AGENTS.md           # Guardrails Zero-Token, Anti-Alucinação e CAPTCHA
│   └── skills/                   # job-tailor-cv, job-tracker, job-daily-check, email-sync
├── profiles/
│   └── master_profile.example.yaml
├── scripts/
│   └── register_daily_task.ps1   # Registro/remoção da tarefa no Task Scheduler
├── src/cv_copilot/
│   ├── core/                     # Modelos, config YAML, SQLite e sync Excel
│   ├── scraper/                  # HTTP/JSON-LD + fallback Playwright seguro
│   ├── resume/                   # Perfil-mestre, ATS matcher, anti-alucinação, docxtpl/PDF e auditoria
│   ├── email_sync/               # Regras determinísticas ATS, checkpoint, IMAP e Gmail API
│   ├── ai/                       # Protocolo LLMProvider, GeminiProvider (google-genai) e classificadores
│   └── cli.py                    # Interface CLI unificada (11 subcomandos)
├── templates/
│   └── cv_template.example.docx  # Template Word anônimo com tags Jinja2 (docxtpl)
└── tests/
    ├── unit/                     # Testes unitários offline (0 tokens)
    ├── integration/              # Testes E2E de Excel, docxtpl e CLI
    ├── contract/                 # Contratos do plugin Antigravity <-> CLI
    └── fixtures/                 # HTMLs de vagas e e-mails ATS anonimizados
```

---

## Qualidade, TDD e Privacidade

O projeto segue **TDD estrito** (*Red → Green → Refactor*), **Conventional Commits** e testes **100% offline** (0 tokens e 0 requisições de rede real):

```powershell
# Ativar hooks locais (Ruff + validação de Conventional Commits)
& "$HOME\.venvs\cv-copilot\Scripts\pre-commit.exe" install
& "$HOME\.venvs\cv-copilot\Scripts\pre-commit.exe" install --hook-type commit-msg

# Lint, formatação e suíte completa com cobertura
& "$HOME\.venvs\cv-copilot\Scripts\ruff.exe" check .
& "$HOME\.venvs\cv-copilot\Scripts\ruff.exe" format --check .
& "$HOME\.venvs\cv-copilot\Scripts\pytest.exe" --cov=cv_copilot --cov-report=term-missing
```

### Privacidade dos Dados
Nenhum dado pessoal, histórico de candidaturas, token ou credencial é versionado. O `.gitignore` bloqueia estritamente:
- `profiles/master_profile.*.yaml` (versionado apenas `*.example.yaml`)
- `config/config.yaml` (versionado apenas `config.example.yaml` e `synonyms.yaml`)
- `templates/cv_template.*.docx` pessoais (versionado apenas `cv_template.example.docx`)
- `data/` (`tracker.db`, `vagas.xlsx`, `daily_digest.md`, `email_checkpoint.json`, sessão do Playwright)
- `applications/`, `.env`, `credentials.json`, `token*.json` e `memory/`

---

## Roadmap

- [x] **Marco 0 — Fundação:** estrutura do pacote, `.gitignore` rigoroso, `pre-commit`, Conventional Commits e CI no GitHub Actions.
- [x] **Marco 1 — Core CLI Determinístico (0 Tokens):** SQLite + deduplicação, sync bidirecional `vagas.xlsx`, scraper HTTP/JSON-LD, Score ATS lexical, validador anti-alucinação e render `.docx` → `.pdf`.
- [x] **Marco 2 — Plugin Antigravity:** manifesto, regras operacionais, 4 skills e testes de contrato validando a CLI.
- [x] **Marco 3 — Automação Diária, Playwright, Gmail & IA Plugável:** fallback Playwright seguro, conector Gmail (IMAP/API), adaptador Gemini Free Tier (`google-genai`), `daily_digest.md` e Windows Task Scheduler.
- [ ] **Marco 4 — Fase 2 (App Web Local & CD):** API FastAPI, interface Web local (Kanban/Tabela + preview ATS), tipagem estrita no CI e empacotamento executável Windows via GitHub Releases.
