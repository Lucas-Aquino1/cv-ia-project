# Memória do Projeto — Copilot de Vagas e Currículos

> **Status:** Marco 0 em andamento (ambiente, Git, CI e base TDD inicializados)
> **Pasta do Projeto:** `C:\Users\lucas\OneDrive\Área de Trabalho\Projeto IA Curriculo`
> **Ambiente Virtual Externo:** `C:\Users\lucas\.venvs\cv-copilot` (Python 3.13.6)
> **Última atualização:** 2026-12-14

---

## 1. Visão Geral e Objetivo

Construir um ecossistema completo para **gestão de candidaturas e adaptação inteligente de currículos**, projetado em duas etapas evolutivas sobre um mesmo núcleo:

1. **Fase 1 (Para Desenvolvedor / Usuário da IDE):** Pacote/Plugin do Antigravity (Skills + scripts CLI determinísticos em Python, com opção de evoluir para MCP), permitindo administrar vagas, adaptar currículos a partir da URL da vaga, verificar status diário nos portais e cruzar atualizações recebidas por e-mail.
2. **Fase 2 (Para Usuários Não-Técnicos):** Aplicativo Web local empacotado em executável/instalador (FastAPI + UI Web), trazendo tela visual completa, agendamento diário e chave de IA configurável (padrão gratuito na nuvem via **Gemini AI Studio Free Tier**).

### Princípio Arquitetural Central: **Zero-Token by Default**
Tudo o que for parametrizável e determinístico **não deve consumir tokens de IA**. A IA atua apenas como camada semântica cirúrgica (recebendo payloads pequenos e estruturados em JSON) para economizar ao máximo planos gratuitos de qualquer LLM.

---

## 2. Decisões de Arquitetura Consolidadas

| Pilar | Decisão Definida | Justificativa / Detalhe |
| :--- | :--- | :--- |
| **Empacotamento Fase 1** | Plugin do Antigravity (`Skills` + CLI Python determinístico) | Fácil de distribuir e usar no Antigravity; mantém a lógica pesada fora do prompt/contexto do agente. |
| **Empacotamento Fase 2** | App Web local (Python/FastAPI + UI React/HTML) empacotado em executável | Reaproveita 100% do core Python da Fase 1 e oferece interface amigável sem exigir IDE. |
| **IA Padrão (Fase 2)** | Gemini Free Tier (Google AI Studio / `google-genai`), plugável | Custo zero para começar, com abstração de provedor para suportar futuramente Groq, OpenRouter ou Ollama local. |
| **Persistência e Planilha** | **SQLite** (fonte transacional) + sincronização com **`.xlsx` / `.csv`** local | Evita perda/corrupção quando o Excel está aberto e mantém planilha amigável para edição e visualização. |
| **Currículo-Mestre e Geração** | Perfil-mestre em **YAML/JSON** + **Template `.docx` com placeholders (`docxtpl`)** → conversão para **`.pdf`** | Preserva 100% do layout visual do Word; a IA só gera um JSON pequeno de ajustes sem reescrever o documento inteiro. |
| **Idiomas** | **Bilíngue (`PT-BR` e `EN`)** | Perfis-mestre e templates `.docx` separados por idioma, selecionáveis manualmente ou pelo idioma da vaga. |
| **E-mail** | **Gmail** via API oficial (OAuth) ou IMAP com filtros determinísticos | Busca e triagem iniciais por remetente/assunto/keywords com 0 tokens. |
| **Navegação e Scraping** | **Híbrido**: HTTP/JSON-LD determinístico primeiro; **Playwright** com perfil persistente quando exigir JS/login; Browser do Antigravity em uso interativo | Menor custo, mais velocidade e menor fragilidade. |
| **Portfólio e GitHub** | **Repositório Público** com separação estrita código vs. dados pessoais | Código, testes, CI, docs e exemplos genéricos vão ao GitHub; dados reais ficam 100% no `.gitignore`. |
| **Fluxo Git e Commits** | **Feature branches + PRs** com **Conventional Commits** + hooks `pre-commit` | Histórico granular e semântico ligado aos ciclos *Red → Green → Refactor*. |
| **Qualidade e TDD** | **TDD estrito (`pytest`)** no Python/CLI/API + **testes de contrato das Skills** | Garante confiabilidade sem gastar tokens em testes, usando fixtures anonimizadas. |
| **CI/CD (GitHub Actions)** | **Fase 1:** `ruff` + `pytest` • **Fase 2:** tipagem estrita, `commitlint` e CD | Entrega valor imediato de engenharia no portfólio sem burocratizar o MVP. |

---

## 3. Separação Estrita: Sem IA vs. Com IA

### 3.1 Camada Determinística (0 Tokens)
- Leitura, escrita e sincronização entre `SQLite` e `vagas.xlsx` / `vagas.csv`.
- Deduplicação de vagas por URL normalizada ou `(empresa, cargo)`.
- Fetch HTTP da URL da vaga e extração de metadados estruturados (`JSON-LD Schema.org/JobPosting`, OpenGraph, meta tags, texto limpo).
- Detecção rápida de vaga encerrada (HTTP `404`/`410`, redirects para home de carreiras, expressões determinísticas como *"vaga encerrada"*, *"no longer accepting applications"*, *"job closed"*).
- Cálculo de **Score ATS lexical** (match exato de competências/keywords do `master_profile` vs. texto da vaga, com dicionário local de sinônimos).
- Renderização do `.docx` adaptado via `docxtpl` + conversão para `.pdf` (Word local / `docx2pdf` com fallback para LibreOffice headless).
- Coleta de e-mails no Gmail por filtros de data, remetentes ATS conhecidos (`greenhouse.io`, `lever.co`, `gupy.io`, `myworkday.com`, `ashbyhq.com`, `linkedin.com`, etc.) e regras de assunto.
- Agendamento diário no Windows (Task Scheduler) e geração do resumo diário em Markdown/HTML.

### 3.2 Camada Semântica (Uso Mínimo de IA)
Chamada somente sob demanda ou quando as regras determinísticas não forem suficientes:
1. **Parser de Vaga Desestruturada:** Extrair requisitos obrigatórios, desejáveis, stack, senioridade e idioma quando não houver `JSON-LD` nem HTML previsível.
2. **Adaptação Cirúrgica de Currículo:** Sugerir reordenação de competências, ajuste de título/resumo profissional e reformulação de bullets **a partir dos fatos existentes no perfil-mestre**, retornando apenas um JSON pequeno de alterações (`cv_patch.json`).
3. **Classificação de E-mail Ambíguo:** Interpretar e-mails que passaram pelo filtro mas não bateram com regras simples de mudança de status.
4. **Fit Qualitativo (opcional):** Explicar lacunas entre o perfil do candidato e a vaga.

### 3.3 Regra Inegociável Anti-Alucinação
- A IA **nunca pode inventar** empresas, cargos, datas, métricas, certificações, idiomas ou tecnologias ausentes no `master_profile`.
- Todo ajuste sugerido referencia o ID do item original no perfil-mestre e passa por **revisão/confirmação** antes de gerar o `.docx`/`.pdf` final (com opção explícita `--auto` se o usuário quiser pular confirmação).

---

## 4. Modelo de Dados e Planilha

### 4.1 Pipeline de Status da Vaga
Fluxo padrão configurável:
1. `Salva`
2. `Candidatura Enviada`
3. `Em Análise`
4. `Teste/Case`
5. `Entrevista RH`
6. `Entrevista Técnica`
7. `Proposta`
8. Estados finais / inativos: `Rejeitada` | `Encerrada` | `Sem Resposta (Ghosting)`
9. Estado auxiliar de automação: `Requer Ação Manual` (ex: login expirado ou CAPTCHA no portal)

### 4.2 Colunas Principais da Planilha (`vagas.xlsx`)
- `id` — Identificador único curto (ex: `JOB-001`)
- `empresa` — Nome da empresa
- `cargo` — Título da vaga
- `status` — Status atual do funil
- `plataforma` — Gupy, LinkedIn, Greenhouse, Lever, Workday, Site próprio, etc.
- `url` — Link direto da vaga
- `idioma` — `pt-BR` ou `en`
- `modelo_trabalho` — Remoto / Híbrido / Presencial
- `localidade` — Cidade/País/Fuso
- `data_descoberta` — Data de cadastro
- `data_candidatura` — Data em que foi enviada
- `ultima_atualizacao` — Timestamp da última mudança de status
- `ultima_checagem` — Timestamp da última verificação automática
- `score_ats` — Percentual de aderência lexical/semântica (`0–100`)
- `curriculo_versao` — Caminho do `.pdf` / `.docx` gerado para aquela vaga
- `ultimo_email_resumo` — Assunto/data do último e-mail vinculado
- `proxima_acao` — Follow-up, estudar tema X, aguardar retorno
- `observacoes` — Notas livres do candidato

### 4.3 Estrutura de Dados do Currículo (`master_profile`)
- `profiles/master_profile.pt.yaml` e `profiles/master_profile.en.yaml`
- Seções com IDs estáveis (`exp_01`, `proj_02`, `skill_python`):
  - Dados pessoais e links (sem dados sensíveis desnecessários em prompts de IA)
  - Variações de título e resumo base
  - Experiências profissionais (empresa, cargo, período, conquistas em bullets atomizados com tags de competência)
  - Projetos relevantes
  - Formação acadêmica e certificações
  - Habilidades agrupadas por categoria e idiomas
- Templates Word em `templates/cv_template.pt.docx` e `templates/cv_template.en.docx` usando tags Jinja2 (`docxtpl`).
- Artefatos por vaga em `applications/<id>-<empresa>-<cargo>/`:
  - `job_snapshot.json` (dados extraídos da vaga)
  - `ats_report.json` (score e keywords encontradas/faltantes)
  - `cv_patch.json` (ajustes aprovados para essa vaga)
  - `Curriculo_<Nome>_<Empresa>.docx`
  - `Curriculo_<Nome>_<Empresa>.pdf`

---

## 5. Fluxos Principais do Sistema

### Fluxo A — Adaptar Currículo para uma Vaga (via URL)
1. Usuário envia URL da vaga (chamando a skill na IDE ou via UI na Fase 2).
2. **Sem IA:** Sistema busca a vaga (HTTP/JSON-LD; se precisar de JS, usa Playwright/navegador). Salva `job_snapshot.json` e cadastra/atualiza a vaga como `Salva`.
3. **Sem IA:** Compara descrição da vaga com `master_profile.{lang}.yaml`, calcula `score_ats` e lista keywords presentes e ausentes.
4. **Com IA (payload compacto):** Envia resumo da vaga + itens relevantes do perfil-mestre e pede apenas um `cv_patch.json` (resumo ajustado, ordem de skills e reescrita fiel de bullets).
5. **Revisão:** Exibe ao usuário o score ATS, o diff proposto (antes vs. depois) e eventuais lacunas reais.
6. **Sem IA:** Após confirmação, aplica `cv_patch.json` no `cv_template.{lang}.docx` via `docxtpl`, gera `.docx` e `.pdf`, registra o caminho na planilha/SQLite e pergunta se já pode marcar como `Candidatura Enviada`.

### Fluxo B — Verificação Diária de Vagas e E-mails
1. Execução agendada diariamente (Windows Task Scheduler) ou acionamento manual (`check-daily`).
2. **Vagas ativas:**
   - Para cada vaga fora dos estados finais:
     - Tenta fetch HTTP leve.
     - Se exigir renderização/sessão, abre no Playwright com perfil persistente (`user_data_dir` local).
     - Se encontrar CAPTCHA, verificação anti-bot ou login expirado: **não tenta burlar**; marca a vaga/execução como `Requer Ação Manual` e registra no relatório diário.
     - Se detectar vaga encerrada e ainda estava em `Salva`, marca `Encerrada`; se já estava `Candidatura Enviada`, sinaliza no relatório para avaliação.
3. **E-mails (Gmail):**
   - Busca apenas mensagens novas desde o último checkpoint.
   - Aplica regras determinísticas por remetente/domínio/palavras-chave.
   - Cruza com vagas abertas no SQLite e sugere/aplica atualização de status (ex: `Entrevista RH`, `Teste/Case`, `Rejeitada`).
   - Apenas e-mails suspeitos/ambíguos passam por classificação via IA.
4. **Saída:** Atualiza SQLite → reexporta `vagas.xlsx` → gera `daily_digest.md` (e notificação no futuro app).

### Fluxo C — Auditoria de Currículos Existentes
- Usuário informa uma vaga (URL ou texto) e um ou mais currículos existentes (`.docx`/`.pdf` ou perfis).
- Sistema extrai texto determinísticamente (`python-docx` / `pypdf`), calcula score ATS e aponta compatibilidade, termos ausentes e qual versão do currículo é melhor usar.

---

## 6. Engenharia, TDD, GitHub e CI/CD (Valor de Portfólio)

Além de resolver a gestão de vagas e currículos, o projeto é estruturado para servir como **case técnico de portfólio no GitHub**, comprovando boas práticas de engenharia de software aplicadas no próprio currículo do autor.

### 6.1 Repositório Público & Privacidade Estrita
- **Visibilidade:** Repositório **Público** no GitHub (criado em breve junto à IDE já conectada ao GitHub).
- **Regra de ouro de segurança:** Nenhum dado pessoal, histórico de candidaturas, token ou credencial pode ser versionado.
  - Sempre no `.gitignore`: `data/`, `applications/`, `profiles/master_profile.*.yaml`, `config/config.yaml`, `templates/cv_template.*.docx` pessoais, `.env`, credenciais OAuth (`credentials.json`, `token.json`), `.venv/`.
  - Sempre versionados como demonstração reproduzível: `profiles/master_profile.example.yaml`, `config/config.example.yaml`, templates `.docx` genéricos/anônimos e fixtures fictícias em `tests/fixtures/`.

### 6.2 Workflow Git, Conventional Commits e Pre-commit
- **Branching:** Feature branches (`feat/<nome>`, `fix/<nome>`, `ci/<nome>`) integradas via **Pull Requests** na `main`.
- **Conventional Commits** atômicos seguindo o ciclo de desenvolvimento:
  - `test: ...` (teste que falha no passo *Red* ou expansão de cobertura)
  - `feat: ...` (implementação mínima no passo *Green*)
  - `refactor: ...` (melhoria estrutural mantendo testes verdes)
  - `docs: ...`, `ci: ...`, `chore: ...`, `fix: ...`
- **Hooks locais (`pre-commit`):**
  - Rodar `ruff check` + `ruff format --check` e bloqueio de arquivos sensíveis/grandes antes de commitar.
  - Validar padrão da mensagem de commit (Conventional Commits) localmente via hook `commit-msg`.

### 6.3 Estratégia de TDD (Análise de Viabilidade Aplicada)
- **Núcleo Python, CLI e Fase 2 App (`pytest` — TDD estrito):**
  1. *Red:* Escrever teste unitário/integração antes do código de produção (SQLite CRUD, sync `vagas.xlsx`, extrator JSON-LD/HTML, score ATS, validador anti-alucinação de `cv_patch.json`, regras determinísticas de e-mail, endpoints FastAPI).
  2. *Green:* Implementar apenas o necessário para passar.
  3. *Refactor:* Limpar duplicações mantendo cobertura alta.
- **Skills Antigravity (`plugin/skills/*/SKILL.md` — Testes de Contrato):**
  - Como instruções Markdown não possuem executor unitário tradicional, o TDD cobre:
    - Toda lógica operacional extraída para comandos da CLI Python (testados via `pytest`);
    - **Testes de contrato** que validam `plugin.json`, o frontmatter YAML obrigatório das `SKILL.md` e garantem que todo comando/flag da CLI referenciado nas skills existe no `--help` real da aplicação.
- **Fixtures Determinísticas:** Páginas HTML/JSON-LD reais anonimizadas e e-mails de ATS simulados garantem que a suíte rode offline, rápido e com **0 tokens**.

### 6.4 CI/CD no GitHub Actions
- **Fase 1 (CI Enxuto — imediato):**
  - Disparado em `push` para `main` e em todo `pull_request`.
  - Etapas: setup Python → cache de dependências → `ruff check` & `ruff format --check` → `pytest` (unitários, integração com fixtures e contratos de `plugin/`).
  - Badges de **CI Status** e documentação clara no `README.md` (incluindo diagrama de arquitetura e guia de uso).
- **Fase 2 (CI/CD Completo — evolução):**
  - Adicionar checagem de tipos estrita (`mypy` ou `pyright`), `commitlint` no PR e relatório de cobertura (`pytest-cov`).
  - Workflow de **CD** em tags `v*.*.*` para gerar build/executável Windows e publicar automaticamente em **GitHub Releases**.

### 6.5 Atenção Operacional: Pasta no OneDrive
- O workspace está em `C:\Users\lucas\OneDrive\Área de Trabalho\Projeto IA Curriculo`.
- Para evitar conflitos de lock em arquivos pelo sync do OneDrive:
  - Manter o ambiente virtual Python (`.venv`) **fora do OneDrive** (ex.: `C:\Users\lucas\.venvs\cv-copilot` ou `UV_PROJECT_ENVIRONMENT`), nunca sincronizado na nuvem.
  - Caso ocorram travamentos no `.git/index.lock` durante commits intensos, avaliar mover o repositório de código para uma pasta local fora do OneDrive (ex.: `C:\Users\lucas\dev\cv-copilot`) mantendo apenas exports/atalhos na nuvem.

---

## 7. Estrutura Planejada de Diretórios

```text
Projeto IA Curriculo/
├── PROJECT_MEMORY.md              # Este documento de memória e decisões
├── README.md                      # Apresentação de portfólio, arquitetura, badges CI
├── .gitignore                     # Bloqueio estrito de dados pessoais, tokens e .venv
├── .pre-commit-config.yaml        # Hooks locais (ruff, commit-msg, checks de segredo)
├── pyproject.toml                 # Dependências Python, ruff, pytest
├── .github/
│   └── workflows/
│       └── ci.yml                 # Fase 1: ruff + pytest em PRs e pushes
├── config/
│   ├── config.example.yaml        # Configuração exemplo (versionada)
│   ├── config.yaml                # Configuração real local (gitignored)
│   └── synonyms.yaml              # Sinônimos ATS locais (0 tokens)
├── data/                          # 100% gitignored
│   ├── tracker.db                 # SQLite (fonte transacional)
│   ├── vagas.xlsx                 # Planilha sincronizada para uso diário
│   └── playwright_profile/        # Sessão persistente local
├── profiles/
│   ├── master_profile.example.yaml # Perfil exemplo anonimizado (versionado)
│   ├── master_profile.pt.yaml     # Perfil-mestre real PT-BR (gitignored)
│   └── master_profile.en.yaml     # Perfil-mestre real EN (gitignored)
├── templates/
│   ├── cv_template.example.docx   # Template genérico para testes/demo (versionado)
│   ├── cv_template.pt.docx        # Template Word real PT-BR (gitignored)
│   └── cv_template.en.docx        # Template Word real EN (gitignored)
├── applications/                  # Saída real por vaga (100% gitignored)
├── src/
│   └── cv_copilot/
│       ├── core/                  # Domínio, SQLite, sync Excel, config
│       ├── scraper/               # HTTP/JSON-LD + Playwright fallback
│       ├── resume/                # Parser, ATS matcher lexical, docxtpl + PDF
│       ├── email_sync/            # Gmail API / IMAP + regras determinísticas
│       ├── ai/                    # Adaptador leve de LLM (Gemini Free Tier / etc.)
│       └── cli.py                 # Interface de linha de comando (0 tokens)
├── tests/
│   ├── unit/                      # Testes unitários TDD por módulo
│   ├── integration/               # Testes de fluxo completo (SQLite/Excel/docx)
│   ├── contract/                  # Validação de plugin.json e SKILL.md <-> CLI
│   └── fixtures/                  # HTMLs, e-mails e perfis fictícios anonimizados
├── plugin/                        # Plugin Antigravity (Fase 1)
│   ├── plugin.json
│   ├── skills/
│   │   ├── job-tailor-cv/SKILL.md
│   │   ├── job-tracker/SKILL.md
│   │   ├── job-daily-check/SKILL.md
│   │   └── email-sync/SKILL.md
│   └── rules/
│       └── AGENTS.md
└── app/                           # Fase 2: FastAPI + Frontend Web + Empacotamento
```

---

## 8. Roadmap em Marcos (Milestones)

- [ ] **Marco 0 — Fundação, Repo GitHub, TDD & CI:**
  - Inicializar Git, `.gitignore` rigoroso, `pyproject.toml` (`pytest`, `ruff`, `pre-commit`), `.github/workflows/ci.yml` (`ruff` + `pytest`) e `README.md`.
  - Conectar ao repositório público no GitHub com primeiro PR e fluxo de Conventional Commits ativo.
  - Definir colunas exatas do `vagas.xlsx`, schema do `tracker.db`, `master_profile.example.yaml` e template de teste `cv_template.example.docx`.
  - Validar conversão `.docx` → `.pdf` no ambiente Windows local (Word COM / LibreOffice) e configurar `.venv` fora do OneDrive.
- [ ] **Marco 1 — Core CLI Determinístico em TDD (0 Tokens):**
  - Via *Red → Green → Refactor*: CRUD de vagas + sync bidirecional `SQLite <-> vagas.xlsx`.
  - Via TDD: extrator de vagas (HTTP + JSON-LD com fixtures) e calculador de score ATS lexical.
  - Via TDD: gerador de currículo (`cv_patch.json` com validador anti-alucinação → `.docx` → `.pdf`).
- [ ] **Marco 2 — Plugin do Antigravity (Fase 1):**
  - Criar `plugin.json`, Skills especializadas e **testes de contrato** garantindo alinhamento `SKILL.md` ↔ CLI.
  - Testar fluxo ponta a ponta com currículo real (local, fora do Git): URL da vaga → revisar diff → gerar `.docx`/`.pdf` → atualizar planilha.
- [ ] **Marco 3 — Automação Diária, Playwright e Gmail:**
  - Via TDD (mocks/fixtures) + teste local: fallback Playwright com perfil persistente (respeitando bloqueios/CAPTCHA com status `Requer Ação Manual`).
  - Implementar conector Gmail (OAuth ou IMAP) com regras determinísticas de status.
  - Configurar agendamento diário no Windows Task Scheduler.
- [ ] **Marco 4 — Fase 2: Aplicativo Web Local Empacotado & CI/CD Completo:**
  - Criar API FastAPI (com testes de API em TDD) expondo o `cv_copilot/core`.
  - Criar UI Web (painel Kanban/Tabela de vagas, preview de currículo/ATS, setup guiado de chave Gemini Free Tier e Gmail).
  - Evoluir CI/CD para incluir tipagem estrita (`mypy`/`pyright`), `commitlint` no CI e CD (empacotamento executável Windows + GitHub Releases).

---

## 9. Pontos em Aberto / Decisões Confirmadas no Marco 0

1. **Conversor de PDF no Windows (Confirmado):** Microsoft Word (`WINWORD.EXE`) está instalado localmente; adotaremos `docx2pdf` / Word COM como padrão com fallback para LibreOffice (`soffice`) caso ausente em outra máquina.
2. **Gmail Auth:** Escolher entre OAuth oficial da Google Cloud API (melhor UX no futuro App) ou IMAP com Senha de App (mais simples no MVP pessoal).
3. **Conflito de Edição na Planilha:** Definir regra clara quando o usuário editar manualmente uma célula no `vagas.xlsx` ao mesmo tempo em que o sistema rodar em segundo plano (ex: timestamp por linha ou `SQLite` prevalece em campos automáticos e `.xlsx` em campos manuais como `observacoes` e `status`).
4. **Template `.docx` Base:** Selecionar ou construir o arquivo Word modelo real do usuário (mantido fora do Git) e uma versão genérica anônima (`cv_template.example.docx`) para o repositório público e testes automatizados.
5. **Local do `.venv` (Confirmado):** Criado fora do OneDrive em `C:\Users\lucas\.venvs\cv-copilot` (usando `venv + pip`, já que `uv` não está instalado).
6. **GitHub CLI (`gh`) e Repositório (Confirmado):** `gh` instalado (`2.106.1`) e autenticado como `Lucas-Aquino1`; repositório público conectado em `https://github.com/Lucas-Aquino1/cv-copilot`.
