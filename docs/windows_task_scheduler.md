# Agendamento Diário no Windows Task Scheduler

Este guia mostra como agendar a verificação diária de vagas (`cv-copilot check-daily`) e a sincronização opcional de e-mails (`--sync-email`) no Windows usando o **Task Scheduler**, gerando `data/daily_digest.md` automaticamente com **0 tokens** por padrão.

---

## 1. Pré-requisitos

1. **Ambiente virtual externo** (recomendado fora do OneDrive, por exemplo `%USERPROFILE%\.venvs\cv-copilot`) com o pacote instalado:
   ```powershell
   & "$HOME\.venvs\cv-copilot\Scripts\pip.exe" install -e .
   ```
2. **Navegador Chromium do Playwright** (necessário apenas se usar fallback para SPAs como Gupy/Workday):
   ```powershell
   & "$HOME\.venvs\cv-copilot\Scripts\playwright.exe" install chromium
   ```
3. **Variáveis de ambiente opcionais** (definidas no usuário do Windows via `setx`, **nunca** commitadas no Git):
   - Para `sync-email` via IMAP (Gmail com Senha de App):
     ```powershell
     setx GMAIL_IMAP_USER "seu-email@gmail.com"
     setx GMAIL_APP_PASSWORD "sua-senha-de-app-16-caracteres"
     ```
   - Para `tailor-cv` ou `sync-email --use-ai` (Gemini Free Tier):
     ```powershell
     setx GEMINI_API_KEY "sua-chave-google-ai-studio"
     ```

---

## 2. Registrar a Tarefa Diária

Na raiz do repositório, execute o script [register_daily_task.ps1](../scripts/register_daily_task.ps1):

```powershell
# Apenas verificação diária de vagas (HTTP + fallback Playwright) às 09:00
.\scripts\register_daily_task.ps1 `
    -PythonExe "$HOME\.venvs\cv-copilot\Scripts\python.exe" `
    -Time "09:00"

# Verificação diária + sincronização determinística de e-mails (IMAP)
.\scripts\register_daily_task.ps1 `
    -PythonExe "$HOME\.venvs\cv-copilot\Scripts\python.exe" `
    -Time "09:00" `
    -SyncEmail
```

Parâmetros disponíveis:
- `-TaskName`: nome da tarefa no Task Scheduler (padrão: `CVCopilotDailyCheck`).
- `-Time`: horário diário no formato `HH:mm` (padrão: `09:00`).
- `-ProjectRoot`: raiz do repositório (padrão: detectado automaticamente).
- `-PythonExe`: caminho do `python.exe` do venv externo (ou variável `CV_COPILOT_PYTHON`).
- `-SyncEmail`: inclui `--sync-email` na execução diária.
- `-NoPlaywright`: desabilita o fallback Playwright (`--no-playwright`).
- `-Unregister`: remove a tarefa agendada.

---

## 3. Testar Manualmente e Consultar o Resumo

Dispare a tarefa imediatamente para validar:

```powershell
Start-ScheduledTask -TaskName "CVCopilotDailyCheck"
Get-ScheduledTaskInfo -TaskName "CVCopilotDailyCheck"
```

Após a execução, consulte:
- `data/daily_digest.md` — resumo diário com vagas verificadas (HTTP vs. Playwright), vagas encerradas (`Salva` vs. alertas em `Candidatura Enviada`), bloqueios de login/CAPTCHA (`Requer Ação Manual`) e próximas ações.
- `data/vagas.xlsx` — planilha sincronizada automaticamente com `ultima_checagem` e status atualizados.

> **Guardrail de segurança:** quando um portal exigir login ou exibir CAPTCHA/Turnstile, o `check-daily` **não tenta burlar** — ele marca a vaga como `Requer Ação Manual` e registra o motivo em `data/daily_digest.md`.

---

## 4. Remover a Tarefa

```powershell
.\scripts\register_daily_task.ps1 -Unregister
```
