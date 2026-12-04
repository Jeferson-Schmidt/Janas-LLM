<#
.SYNOPSIS
    Uma execucao do Radar de IA, garantindo o janas-server no ar.

.DESCRIPTION
    1. Se ja houver janas-server respondendo em 8080, usa esse e NAO o encerra
       (se ele estiver sem -Embeddings, a pre-selecao usa so palavras-chave).
    2. Senao, inicia o servidor com o run-chat-web.ps1 do Janas, COM
       -Embeddings, espera responder e, no fim, encerra SO o processo que este
       script iniciou (pelo PID, com a arvore dele).
    3. Roda "python -m src.run_daily" no venv deste projeto.

.PARAMETER SemEnvio
    Avalia e monta o resumo, mas nao envia ao Telegram nem marca enviado.
#>

param(
    [switch]$SemEnvio,
    [ValidateSet('qwen3.6-35b-a3b', 'qwen3-next-80b-a3b-q')]
    [string]$Modelo = 'qwen3.6-35b-a3b',
    [int]$EsperaMaxSegundos = 600,
    # Liga o monitor do Janas (http://127.0.0.1:8080/monitor) no servidor que
    # este script iniciar. Nao muda um servidor que ja estava no ar.
    [switch]$Monitor
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$janasRoot = Split-Path -Parent $root
$venvPython = Join-Path $root '.venv\Scripts\python.exe'
$serverScript = Join-Path $janasRoot 'scripts\run-chat-web.ps1'
$modelsUrl = 'http://127.0.0.1:8080/v1/models'

if (-not (Test-Path -LiteralPath $venvPython)) { throw 'Ambiente virtual nao encontrado. Rode primeiro: .\setup.ps1' }

function Test-Servidor {
    try { $null = Invoke-RestMethod -Uri $modelsUrl -TimeoutSec 3; return $true } catch { return $false }
}

$iniciado = $null
$codigo = 1
try {
    if (Test-Servidor) {
        Write-Host 'janas-server ja estava no ar: sera usado e mantido ligado.'
    }
    else {
        Write-Host "Iniciando o janas-server ($Modelo, com embeddings)..."
        $argumentos = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$serverScript`"", '-Model', $Modelo, '-Embeddings')
        if ($Monitor) { $argumentos += '-Monitor'; Write-Host 'Monitor: http://127.0.0.1:8080/monitor' }
        $iniciado = Start-Process -FilePath 'powershell.exe' -WindowStyle Minimized -PassThru -ArgumentList $argumentos
        $limite = (Get-Date).AddSeconds($EsperaMaxSegundos)
        while (-not (Test-Servidor)) {
            if ($iniciado.HasExited) { throw "o janas-server terminou durante a partida (codigo $($iniciado.ExitCode)); veja D:\Janas LLM\logs" }
            if ((Get-Date) -gt $limite) { throw "o janas-server nao respondeu em $EsperaMaxSegundos s" }
            Start-Sleep -Seconds 5
        }
        Write-Host "janas-server no ar (PID do script: $($iniciado.Id))."
    }

    $argumentos = @('-m', 'src.run_daily')
    if ($SemEnvio) { $argumentos += '--sem-envio' }
    Push-Location $root
    try {
        & $venvPython @argumentos
        $codigo = $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
}
finally {
    if ($iniciado -and -not $iniciado.HasExited) {
        Write-Host "Encerrando o janas-server iniciado por este script (PID $($iniciado.Id))..."
        & taskkill.exe /PID $iniciado.Id /T /F | Out-Null
    }
}
exit $codigo
