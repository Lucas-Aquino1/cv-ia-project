# Regras Operacionais — CV Copilot

Estas diretrizes aplicam-se sempre que o plugin `cv-copilot` estiver ativo.

## 1. Princípio Zero-Token by Default (CLI Primeiro)

- Sempre prefira executar comandos determinísticos da CLI `cv-copilot` (**0 tokens**) antes de acionar o modelo de linguagem.
- Utilize a CLI para persistência (`SQLite` ↔ `vagas.xlsx`), extração estruturada de vagas (`HTTP`/`JSON-LD`), cálculo lexical de score ATS, renderização de documentos e filtragem inicial de e-mails.
- Acione o modelo de linguagem apenas como camada semântica cirúrgica, enviando payloads JSON compactos (resumo da vaga, itens relevantes do perfil-mestre ou e-mails ambíguos).

## 2. Regra Inegociável Anti-Alucinação

- **Nunca invente** empresas, cargos, datas, métricas, certificações, idiomas ou tecnologias ausentes no `master_profile` (`profiles/master_profile.{lang}.yaml`).
- Toda sugestão de adaptação no `cv_patch.json` deve referenciar o ID estável do item original no `master_profile` (ex.: `exp_01`, `proj_02`, `skill_python`).
- Lacunas reais entre o perfil do candidato e os requisitos da vaga devem ser reportadas de forma transparente ao usuário, jamais preenchidas com conteúdo fictício.

## 3. Guardrail de Navegador e Portais

- **Nunca tente burlar** CAPTCHA, Cloudflare Turnstile, verificações anti-bot ou login walls em portais de vagas.
- Ao encontrar qualquer bloqueio de autenticação ou desafio anti-bot, interrompa a coleta automática daquela vaga, marque o status como **`Requer Ação Manual`** e registre a pendência para o usuário.

## 4. Diff e Confirmação Antes de Gerar Documentos Finais

- Sempre exiba ao usuário o score ATS calculado, o **diff** (antes vs. depois) das alterações propostas no `cv_patch.json` e eventuais lacunas reais.
- Peça confirmação explícita antes de renderizar os arquivos finais `.docx` e `.pdf`, **salvo** quando o usuário informar explicitamente a flag `--auto`.

## 5. Privacidade e Portabilidade

- Nunca grave caminhos absolutos de máquina pessoal, tokens OAuth, senhas ou dados pessoais reais em arquivos versionados do plugin ou em prompts desnecessários.
- Referencie sempre caminhos relativos ao diretório do projeto (`profiles/`, `templates/`, `data/`, `applications/`, `config/`).
