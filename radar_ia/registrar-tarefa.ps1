<#
.SYNOPSIS
    Agenda a execucao diaria do Radar de IA no Agendador de Tarefas.

.DESCRIPTION
    Cria (ou substitui) a tarefa "Radar de IA" do usuario atual, que roda
    run-daily.ps1 todo dia no horario escolhido. A tarefa roda so com o usuario
    logado (nao guarda senha). Se o PC estiver desligado no horario, roda
    assim que for possivel.

    Para remover: .\registrar-tarefa.ps1 -Remover

.PARAMETER Horario
    Hora da execucao diaria (HH:mm). Padrao 07:00.
#>

param(
    [ValidatePattern('^\d{2}:\d{2}$')]
    [string]$Horario = '07:00',
    [switch]$Remover
)

$ErrorActionPreference = 'Stop'
$nome = 'Radar de IA'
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
    -Description 'Busca artigos e novidades de IA e envia os destaques do dia pelo Telegram (radar_ia).' -Force | Out-Null
Write-Host "Tarefa '$nome' agendada para todo dia as $Horario."
Write-Host 'Ver/rodar a mao: Agendador de Tarefas > Biblioteca > Radar de IA.'


