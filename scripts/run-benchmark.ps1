param(
    # Nome do catalogo do Janas ou caminho de um arquivo .jns.
    [string]$Model = 'qwen3-4b',
    [switch]$CpuOnly,
    # Cache de especialistas fixo (GiB). 0 = automatico (RAM livre - reserva).
    [ValidateRange(0, 1024)]
    [double]$Cache = 0,
    # Tokens por bloco na leitura do prompt (JANAS_PREFILL_BLOCK). 0 = padrao do Janas.
    [ValidateSet(0, 256, 512, 1024, 2048, 4096)]
    [int]$PrefillBlock = 0,
    # Contexto do teste (o janas-bench usa o seu proprio se 0).
    [int]$Context = 0,
    # Argumentos extras repassados ao janas-bench (ex.: '--rounds','2').
    [string[]]$Extra = @()
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$benchmarkExecutable = Join-Path $projectRoot 'bin\janas\janas-bench.exe'
$modelDirectory = Join-Path $projectRoot 'models'
$resultDirectory = Join-Path $projectRoot 'results'
# A mesma pasta de cache do run-chat-web.ps1: as escolhas medidas aqui
# (threads, dispositivos) valem tambem para o servidor.
$cacheDirectory = Join-Path $projectRoot 'cache\janas'

if (-not (Test-Path -LiteralPath $benchmarkExecutable)) {
    throw 'janas-bench nao encontrado. Execute primeiro .\scripts\install-janas.ps1.'
}

New-Item -ItemType Directory -Path $modelDirectory, $resultDirectory, $cacheDirectory -Force | Out-Null
$saved = @{}
foreach ($name in 'JANAS_MODELS', 'JANAS_GPU', 'JANAS_CACHE_DIR', 'JANAS_PREFILL_BLOCK') {
    $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$env:JANAS_MODELS = $modelDirectory
$env:JANAS_CACHE_DIR = $cacheDirectory

try {
    if ($CpuOnly) {
        $env:JANAS_GPU = '0'
        Write-Host "Executando $Model sem GPU."
    } else {
        Remove-Item Env:JANAS_GPU -ErrorAction SilentlyContinue
        Write-Host "Executando $Model com a selecao automatica de CPU/GPU do Janas."
    }
    if ($PrefillBlock -gt 0) {
        $env:JANAS_PREFILL_BLOCK = "$PrefillBlock"
        Write-Host "Bloco do prompt: $PrefillBlock tokens."
    } else {
        Remove-Item Env:JANAS_PREFILL_BLOCK -ErrorAction SilentlyContinue
    }

    $benchArguments = @($Model, '--reserve', '6', '--cache-dir', $cacheDirectory)
    if ($Cache -gt 0) {
        $benchArguments += @('--cache', $Cache.ToString([Globalization.CultureInfo]::InvariantCulture))
        Write-Host ('Cache de especialistas fixo: {0} GiB.' -f $Cache)
    }
    if ($Context -gt 0) {
        $benchArguments += @('--ctx', "$Context")
    }
    $benchArguments += $Extra

    Push-Location $resultDirectory
    # Com 'Stop', uma linha do janas-bench no stderr (ex.: "multi-token
    # prediction from ...-mtp.jns, found beside the model") encerraria o
    # script no PowerShell 5.1.
    $ErrorActionPreference = 'Continue'
    try {
        & $benchmarkExecutable @benchArguments 2>&1 | ForEach-Object { "$_" }
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = 'Stop'
        Pop-Location
    }
    if ($exitCode -ne 0) {
        throw "janas-bench terminou com codigo $exitCode."
    }
} finally {
    foreach ($name in $saved.Keys) {
        if ($null -eq $saved[$name]) {
            Remove-Item "Env:$name" -ErrorAction SilentlyContinue
        } else {
            Set-Item "Env:$name" $saved[$name]
        }
    }
}
