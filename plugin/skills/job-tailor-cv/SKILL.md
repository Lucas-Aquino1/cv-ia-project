---
name: job-tailor-cv
description: Adapta um currículo para uma vaga específica a partir da URL ou arquivo da vaga, combinando extração determinística, cálculo de score ATS, geração fiel de cv_patch.json a partir do master_profile, revisão de diff e renderização em .docx e .pdf.
---

# Skill: job-tailor-cv

Adapta o currículo do candidato para uma vaga-alvo mantendo fidelidade estrita ao `master_profile` e preservando o layout do template Word (`docxtpl`).

## Objetivo

Receber uma URL (ou arquivo local com a descrição da vaga), executar a camada determinística de coleta e score ATS com 0 tokens, propor um `cv_patch.json` cirúrgico e gerar os artefatos finais (`.docx` e `.pdf`) somente após revisão do usuário (ou com `--auto`).

## Comandos CLI

```bash
cv-copilot doctor
cv-copilot init
cv-copilot add-job --url "<URL_DA_VAGA>"
cv-copilot match-ats --job-id "<JOB_ID>" --profile "profiles/master_profile.pt.yaml"
cv-copilot render-cv --job-id "<JOB_ID>" --patch "applications/<PASTA_VAGA>/cv_patch.json"
cv-copilot sync-sheet
```

## Fluxo de Execução

1. **Verificação inicial (0 tokens):** Se necessário, valide o ambiente com `cv-copilot doctor` e garanta que o workspace local esteja inicializado com `cv-copilot init`.
2. **Cadastro e extração determinística da vaga (0 tokens):**
   - Execute `cv-copilot add-job` com a URL ou arquivo da vaga para salvar `job_snapshot.json` em `applications/<id>-<empresa>-<cargo>/` e registrar a vaga como `Salva` no SQLite.
   - Se a página exigir JavaScript/sessão ou retornar bloqueio/CAPTCHA, não tente burlar: marque `Requer Ação Manual` e peça a descrição ou intervenção do usuário.
3. **Cálculo de aderência ATS lexical (0 tokens):**
   - Execute `cv-copilot match-ats` comparando `job_snapshot.json` com `profiles/master_profile.{lang}.yaml` e `config/synonyms.yaml`.
   - Leia o `ats_report.json` gerado (score `0–100`, keywords presentes e ausentes).
4. **Adaptação cirúrgica (uso mínimo de IA):**
   - A partir do resumo da vaga e dos blocos relevantes do `master_profile`, elabore `cv_patch.json` reordenando habilidades, ajustando título/resumo e refinando bullets **exclusivamente com fatos presentes no `master_profile`**, referenciando os IDs originais (`exp_*`, `proj_*`, `skill_*`).
5. **Revisão obrigatória:**
   - Apresente o score ATS, as lacunas reais e o diff antes vs. depois do `cv_patch.json`.
   - Solicite confirmação explícita antes da renderização (exceto se o usuário solicitar `--auto`).
6. **Renderização e atualização do tracker (0 tokens):**
   - Execute `cv-copilot render-cv` para aplicar `cv_patch.json` em `templates/cv_template.{lang}.docx` e converter para `.pdf`.
   - Sincronize a planilha com `cv-copilot sync-sheet` e pergunte se deseja atualizar o status para `Candidatura Enviada`.

## Saída Esperada

- **Resumo da Vaga:** `id`, `empresa`, `cargo`, `idioma`, `modelo_trabalho` e `status`.
- **Relatório ATS:** Score `0–100`, lista de keywords encontradas e lista de lacunas reais ausentes no `master_profile`.
- **Diff Proposto:** Comparação clara (antes vs. depois) de cada alteração em `cv_patch.json` com referência ao ID de origem.
- **Artefatos Gerados (após aprovação ou `--auto`):**
  - `applications/<id>-<empresa>-<cargo>/job_snapshot.json`
  - `applications/<id>-<empresa>-<cargo>/ats_report.json`
  - `applications/<id>-<empresa>-<cargo>/cv_patch.json`
  - `applications/<id>-<empresa>-<cargo>/Curriculo_<Nome>_<Empresa>.docx`
  - `applications/<id>-<empresa>-<cargo>/Curriculo_<Nome>_<Empresa>.pdf`
- **Próxima Ação:** Pergunta explícita se o usuário deseja marcar a vaga como `Candidatura Enviada`.

## Guardrails

- **Zero-Token by Default:** Execute coleta, score ATS e renderização via CLI antes de qualquer chamada ao modelo de linguagem.
- **Anti-Alucinação:** Nunca invente empresas, cargos, datas, métricas, certificações ou tecnologias fora do `master_profile`.
- **Confirmação Obrigatória:** Sempre exiba o diff e aguarde aprovação antes de gerar `.docx`/`.pdf` finais, salvo uso explícito de `--auto`.
- **Navegador Seguro:** Nunca tente burlar CAPTCHA, Turnstile ou login walls; marque `Requer Ação Manual`.
