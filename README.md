# CV Copilot — Gestão de Vagas & Adaptação de Currículos

[![CI](https://github.com/Lucas-Aquino1/cv-ia-project/actions/workflows/ci.yml/badge.svg)](https://github.com/Lucas-Aquino1/cv-ia-project/actions/workflows/ci.yml)

Copilot **Zero-Token by Default** para administrar candidaturas em planilha local (`SQLite` + `.xlsx`), calcular aderência ATS, adaptar currículos `.docx`/`.pdf` a partir de uma vaga e monitorar atualizações em portais e no Gmail.

> **Arquitetura em 2 Fases:**
> 1. **Fase 1 (Dev / Antigravity):** CLI Python determinística + Plugin do Antigravity (`Skills`).
> 2. **Fase 2 (Usuário Final):** App Web local empacotado (FastAPI + UI Web) com provedor padrão gratuito (**Gemini Free Tier**).

---

## Princípio de Economia de Tokens

- **0 Tokens (Camada Determinística):** CRUD SQLite/Excel, extração HTTP/JSON-LD de vagas, score ATS lexical, renderização `.docx` (`docxtpl`) + `.pdf`, triagem de e-mails por regras e agendamento diário.
- **Uso Mínimo de IA (Camada Semântica):** Apenas extração de vagas sem estrutura clara, geração de `cv_patch.json` fiel ao perfil-mestre (anti-alucinação) e classificação de e-mails ambíguos.

---

## Configuração do Ambiente (Windows)

O ambiente virtual fica **fora do OneDrive** para evitar travamentos de sincronização em `.venv` e arquivos de cache:

```powershell
# Criar ambiente virtual externo
python -m venv C:\Users\lucas\.venvs\cv-copilot

# Instalar projeto em modo editável com dependências de desenvolvimento
C:\Users\lucas\.venvs\cv-copilot\Scripts\pip.exe install -e ".[dev]"

# Ativar hooks locais (Ruff + Conventional Commits)
C:\Users\lucas\.venvs\cv-copilot\Scripts\pre-commit.exe install
C:\Users\lucas\.venvs\cv-copilot\Scripts\pre-commit.exe install --hook-type commit-msg
```

### Rodar Lint e Testes (TDD)

```powershell
C:\Users\lucas\.venvs\cv-copilot\Scripts\ruff.exe check .
C:\Users\lucas\.venvs\cv-copilot\Scripts\ruff.exe format --check .
C:\Users\lucas\.venvs\cv-copilot\Scripts\pytest.exe --cov=cv_copilot
```

---

## Privacidade dos Dados

Nenhum dado pessoal é versionado no repositório público. Arquivos reais devem permanecer apenas localmente em pastas/arquivos protegidos pelo `.gitignore`:

- `profiles/master_profile.pt.yaml` e `profiles/master_profile.en.yaml` (use `master_profile.example.yaml` como base)
- `config/config.yaml` (use `config/config.example.yaml` como base)
- `data/` (`tracker.db`, `vagas.xlsx`, sessão do Playwright)
- `applications/` (currículos gerados por vaga)
