<#
.SYNOPSIS
    Agenda a execucao diaria do agente de editais no Agendador de Tarefas.

.DESCRIPTION
    Cria (ou substitui) a tarefa "Agente de editais" do usuario atual, que roda
    run-daily.ps1 todo dia no horario escolhido. A tarefa roda so com o usuario
    logado (nao guarda senha). Se o PC estiver desligado no horario, roda
    assim que for possivel.

    Para remover: .\registrar-tarefa.ps1 -Remover

.PARAMETER Horario
    Hora da execucao diaria (HH:mm). Padrao 03:00.
#>

param(
    [ValidatePattern('^\d{2}:\d{2}$')]
    [string]$Horario = '03:00',
    [switch]$Remover
)

$ErrorActionPreference = 'Stop'
$nome = 'Agente de editais'
$script = Join-Path $PSScriptRoot 'run-daily.ps1'

if ($Remover) {
    Unregister-ScheduledTask -TaskName $nome -Confirm:$false
    Write-Host "Tarefa '$nome' removida."
    return
}

$acao = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File `"$script`"" `
    -WorkingDirectory $PSScriptRoot
$gatilho = New-ScheduledTaskTrigger -Daily -At $Horario
$opcoes = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 6) `
    -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $nome -Action $acao -Trigger $gatilho -Settings $opcoes `
    -Description 'Busca editais de concursos e envia a lista do dia pelo Telegram (concursos_agent).' -Force | Out-Null
Write-Host "Tarefa '$nome' agendada para todo dia as $Horario."
Write-Host 'Ver/rodar a mao: Agendador de Tarefas > Biblioteca > Agente de editais.'
