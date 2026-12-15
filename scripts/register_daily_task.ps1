<#
.SYNOPSIS
    Registra ou remove a tarefa diária do CV Copilot no Windows Task Scheduler.

.DESCRIPTION
    Agenda a execução diária de `cv-copilot check-daily` (com fallback Playwright e
    opcionalmente sincronização determinística de e-mails) usando o ambiente virtual
    Python informado ou detectado automaticamente.

.EXAMPLE
    .\scripts\register_daily_task.ps1 -PythonExe "$HOME\.venvs\cv-copilot\Scripts\python.exe" -Time "09:00" -SyncEmail

.EXAMPLE
    .\scripts\register_daily_task.ps1 -Unregister
#>
[CmdletBinding()]
param(
    [string]$TaskName = "CVCopilotDailyCheck",
    [string]$Time = "09:00",
    [string]$ProjectRoot = "",
    [string]$PythonExe = "",
    [switch]$SyncEmail,
    [switch]$NoPlaywright,
    [switch]$Unregister
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if ($Unregister) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $existing) {
        Write-Host "Tarefa '$TaskName' não encontrada no Task Scheduler."
        exit 0
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Tarefa '$TaskName' removida com sucesso."
    exit 0
}

if ([string]::IsNullOrWhiteSpace($ProjectRoot)) {
    $ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
} else {
    $ProjectRoot = (Resolve-Path $ProjectRoot).Path
}

if ([string]::IsNullOrWhiteSpace($PythonExe)) {
    if (-not [string]::IsNullOrWhiteSpace($env:CV_COPILOT_PYTHON)) {
        $PythonExe = $env:CV_COPILOT_PYTHON
    } else {
        $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
        if ($null -eq $pythonCmd) {
            throw "Python não encontrado. Informe -PythonExe apontando para o python.exe do venv externo."
        }
        $PythonExe = $pythonCmd.Source
    }
}

if (-not (Test-Path -LiteralPath $PythonExe)) {
    throw "Executável Python não encontrado em: $PythonExe"
}

$cliArgs = @("-m", "cv_copilot.cli", "check-daily")
if ($SyncEmail) {
    $cliArgs += "--sync-email"
}
if ($NoPlaywright) {
    $cliArgs += "--no-playwright"
}

$argumentString = $cliArgs -join " "
$action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument $argumentString `
    -WorkingDirectory $ProjectRoot

$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Execução diária determinística do CV Copilot (check-daily + daily_digest.md)." `
    -Force | Out-Null

Write-Host "Tarefa '$TaskName' registrada com sucesso para rodar diariamente às $Time."
Write-Host "Diretório de trabalho: $ProjectRoot"
Write-Host "Comando: `"$PythonExe`" $argumentString"
