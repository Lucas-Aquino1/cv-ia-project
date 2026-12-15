---
name: job-tailor-cv
description: Adapta um currículo para uma vaga específica a partir da URL ou arquivo da vaga, combinando extração determinística, cálculo de score ATS, geração fiel de cv_patch.json a partir do master_profile, revisão de diff e renderização em .docx e .pdf.
---

# Skill: job-tailor-cv

Adapta o currículo do candidato para uma vaga-alvo mantendo fidelidade estrita ao `master_profile` e preservando o layout do template Word (`docxtpl`).

## Objetivo

Receber uma URL (ou arquivo local com a descrição da vaga), executar a camada determinística de coleta e score ATS com 0 tokens, propor um `cv_patch.json` cirúrgico e gerar os artefatos finais (`.docx` e `.pdf`) somente após revisão do usuário (ou com `--auto`).

## Fluxo de Execução

1. **Verificação inicial (0 tokens):** Se necessário, valide o ambiente com `cv-copilot doctor` e garanta que o workspace local esteja inicializado (`cv-copilot init`).
2. **Cadastro e extração determinística da vaga (0 tokens):**
   - Execute `cv-copilot add-job` com a URL ou arquivo da vaga para salvar `job_snapshot.json` em `applications/<id>-<empresa>-<cargo>/` e registrar a vaga como `Salva` no SQLite.
   - Se a página exigir JavaScript/sessão ou retornar bloqueio/CAPTCHA, não tente burlar: marque `Requer Ação Manual` e peça a descrição ou intervenção do usuário.
3. **Cálculo de aderência ATS lexical (0 tokens):**
   - Execute `cv-copilot match-ats` comparando o `job_snapshot.json` com `profiles/master_profile.{lang}.yaml` e `config/synonyms.yaml`.
   - Leia o `ats_report.json` gerado (score `0–100`, termos encontrados e termos ausentes).
4. **Adaptação cirúrgica (uso mínimo de IA):**
   - A partir do resumo da vaga e dos blocos relevantes do `master_profile`, elabore `cv_patch.json` reordenando habilidades, ajustando título/resumo e refinando bullets **exclusivamente com fatos presentes no `master_profile`**, referenciando os IDs originais.
5. **Revisão obrigatória:**
   - Apresente o score ATS, as lacunas reais e o diff antes vs. depois do `cv_patch.json`.
   - Solicite confirmação explícita antes da renderização (exceto se o usuário solicitar `--auto`).
6. **Renderização e atualização do tracker (0 tokens):**
   - Execute `cv-copilot render-cv` para aplicar `cv_patch.json` em `templates/cv_template.{lang}.docx` e converter para `.pdf`.
   - Sincronize a planilha com `cv-copilot sync-sheet` e pergunte se deseja atualizar o status para `Candidatura Enviada`.
