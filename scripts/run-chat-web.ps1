param(
    # qwen3.6-35b-a3b: o mais rapido (~700 tok/s de leitura, ~70 de geracao).
    # qwen4-35b-a3b-gsq: Qwen4 GSQ-RCO de 3,25 bits, o melhor em raciocinio nos
    #   testes de 11/12/2026; cabe inteiro na RAM, mas ~3x mais lento por token
    #   (o Janas ainda nao roda o Qwen4 inteiro na GPU dedicada).
    # qwen4-35b-a3b-q4: Qwen4 Q4_K_M (30,6 GB). qwen3-next-80b-a3b-q: o 80B.
    [ValidateSet('qwen3.6-35b-a3b', 'qwen4-35b-a3b-gsq', 'qwen4-35b-a3b-q4', 'qwen3-next-80b-a3b-q')]
    [string]$Model = 'qwen3.6-35b-a3b',
    # Limite de tokens de raciocinio quando o pedido nao diz (--reasoning-budget).
    # -1 = sem limite (padrao). O Cline nao manda reasoning_effort; num modelo
    # que pensa muito, um limite (ex.: 4096) evita respostas longas demais.
    [int]$ReasoningBudget = -1,
    # O KV cache do contexto inteiro e alocado na partida: no modo automatico,
    # um valor maior tira memoria do cache de especialistas.
    # O AgenteV2 usa no maximo 65535 (config.CONTEXT_WINDOW).
    [ValidateSet(4096, 8192, 16384, 65536, 200000)]
    [int]$Context = 65536,
    # A GPU (RTX 5070) e o padrao desde 03/12/2026: no Janas v2026.11.28 ela
    # roda cada passo inteiro, com uma faixa de especialistas na VRAM (~2-2,5x
    # mais rapido que so a CPU neste PC). -CpuOnly (ou -Gpu:$false) forca a CPU.
    [switch]$CpuOnly,
    # Mantido para os comandos antigos: -Gpu nao muda nada (ja e o padrao);
    # -Gpu:$false forca a CPU, como antes.
    [switch]$Gpu,
    # Memoria (GiB) para o cache de especialistas do Janas. 0 (padrao) =
    # automatico, como antes: o Janas escolhe o tamanho e deixa --reserve 6 GiB
    # para os outros programas. Com um valor, o cache fica fixo nesse tamanho.
    [ValidateRange(0, 1024)]
    [double]$Cache = 0,
    # Tokens por bloco na leitura do prompt (JANAS_PREFILL_BLOCK). Cada bloco
    # rele do SSD os especialistas que nao estao na memoria: blocos maiores
    # releem menos vezes. 0 = padrao do Janas (256 no qwen35moe). 1024 desde
    # 11/12/2026: no 80B (que le do SSD) a leitura do prompt subiu de 64 para
    # 99-112 tok/s; no 35B com cache de 14 GiB, neutro (diferenca no ruido).
    [ValidateSet(0, 256, 512, 1024, 2048, 4096)]
    [int]$PrefillBlock = 1024,
    # Carrega tambem o modelo de embeddings (models\qwen3-embedding*.jns) e
    # liga /v1/embeddings, usado pelo RAG do AgenteV2 (rag.ps1 e a ferramenta
    # buscar_documentos). Ocupa ~2 GiB a mais de memoria.
    [switch]$Embeddings,
    # Liga a pagina do motor em funcionamento (janas-server --monitor):
    # http://127.0.0.1:8080/monitor, uma amostra por segundo (velocidade das
    # ultimas respostas, cache de especialistas, GPU, memoria e processador).
    # So contadores e tempos: o texto dos prompts e respostas nao aparece.
    # Custo desprezivel; "Look inside the layers" custa ~2% so enquanto aberto.
    [switch]$Monitor,
    # Mostra o comando e os limites de memoria sem iniciar o servidor.
    [switch]$DryRun
)

# Limites do -Cache. Com --cache explicito o Janas NAO aplica o --reserve,
# entao quem protege os outros programas e este script:
#   - teto fixo: metade da RAM. O autor do Janas mede o Qwen3-Next-80B com
#     12-16 GiB de cache numa maquina de 32 GB; acima disso o ganho e pequeno
#     (os especialistas mais usados ja cabem) e sobra menos RAM para o cache de
#     arquivos do Windows, que tambem acelera a leitura do SSD;
#   - limite do momento: a RAM disponivel agora menos uma margem, que cobre o
#     que o janas-server usa alem do cache (pesos fora dos especialistas, estado
#     do contexto, conversas mantidas: ~4 GiB) e folga para os programas abertos
#     crescerem (~2 GiB).
$CacheMaxFractionOfRam = 0.50
$CacheSafetyMarginGiB = 6
$CacheMinGiB = 1

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$serverExecutable = Join-Path $projectRoot 'bin\janas\janas-server.exe'
$modelDirectory = Join-Path $projectRoot 'models'
# Nome do parametro -> arquivo do modelo. O bloco MTP (...-mtp*.jns) fica ao
# lado e o janas-server o carrega sozinho; ele nunca e o modelo principal.
$modelFiles = @{
    'qwen3.6-35b-a3b'      = 'qwen3.6-35b-a3b-q4km.jns'
    'qwen4-35b-a3b-gsq'    = 'qwen4-35b-a3b-gsq-iq3xxs.jns'
    'qwen4-35b-a3b-q4'     = 'qwen4-35b-a3b-gq4km.jns'
    'qwen3-next-80b-a3b-q' = 'qwen3-next-80b-a3b-q4km.jns'
}
$modelFile = Get-Item -LiteralPath (Join-Path $modelDirectory $modelFiles[$Model]) -ErrorAction SilentlyContinue
if (-not $modelFile) {
    # nome diferente do esperado (outra quantizacao): o primeiro .jns com o prefixo, sem os blocos MTP
    $modelFile = Get-ChildItem -LiteralPath $modelDirectory -Filter "$Model*.jns" -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -notmatch '-mtp' } | Select-Object -First 1
}
$previousModels = $env:JANAS_MODELS
$previousGpu = $env:JANAS_GPU
$previousGpuDevice = $env:JANAS_GPU_DEVICE
$previousCacheDir = $env:JANAS_CACHE_DIR
$previousPrefillBlock = $env:JANAS_PREFILL_BLOCK
# Cache do Janas (conversas guardadas pelo --keep-disk, perfil dos
# especialistas, tuning) fora do C:, que tem pouco espaco. Sem isso ia para
# %LOCALAPPDATA%\janas. Vale so para o servidor iniciado aqui. Desde a versao
# de 09/12/2026 o Janas tem a variavel propria JANAS_CACHE_DIR (a pasta em si,
# sem o "\janas" que ele acrescentava ao XDG_CACHE_HOME); a pasta e a mesma.
$cacheDirectory = Join-Path $projectRoot 'cache\janas'

if (-not (Test-Path -LiteralPath $serverExecutable)) {
    throw 'janas-server nao encontrado. Execute primeiro .\scripts\install-janas.ps1.'
}
if (-not $modelFile) {
    throw "Modelo $Model nao encontrado em models/. Baixe-o primeiro com janas-get.exe."
}
$embeddingFile = $null
if ($Embeddings) {
    $embeddingFile = Get-ChildItem -LiteralPath $modelDirectory -Filter 'qwen3-embedding*.jns' -File -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $embeddingFile) {
        throw 'Modelo de embeddings nao encontrado em models/. Baixe-o com: .\bin\janas\janas-get.exe qwen3-embedding-0.6b --dir .\models'
    }
    # O modelo de embeddings ocupa memoria fora do cache de especialistas.
    $CacheSafetyMarginGiB += 2
}

function Get-CacheLimit {
    # Win32_PerfFormattedData_PerfOS_Memory tem o mesmo nome em qualquer idioma
    # do Windows (os contadores do Get-Counter sao traduzidos).
    $os = Get-CimInstance Win32_OperatingSystem
    $totalGiB = $os.TotalVisibleMemorySize / 1MB
    try {
        $availableGiB = (Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory).AvailableMBytes / 1024
    }
    catch {
        $availableGiB = $os.FreePhysicalMemory / 1MB
    }
    # Truncados a 0,1 GiB, para nunca mostrar um limite maior que o real.
    $fixedCapGiB = [math]::Floor($totalGiB * $CacheMaxFractionOfRam * 10) / 10
    $nowCapGiB = [math]::Floor(($availableGiB - $CacheSafetyMarginGiB) * 10) / 10
    [pscustomobject]@{
        TotalGiB     = $totalGiB
        AvailableGiB = $availableGiB
        FixedCapGiB  = $fixedCapGiB
        NowCapGiB    = $nowCapGiB
        MaxGiB       = [math]::Min($fixedCapGiB, $nowCapGiB)
    }
}

if ($Cache -gt 0) {
    $limit = Get-CacheLimit
    $details = ('RAM total {0:N1} GiB; disponivel agora {1:N1} GiB. Limite fixo: {2:P0} da RAM = {3:N1} GiB. ' +
        'Limite agora: disponivel - {4} GiB de margem = {5:N1} GiB.') -f
    $limit.TotalGiB, $limit.AvailableGiB, $CacheMaxFractionOfRam, $limit.FixedCapGiB, $CacheSafetyMarginGiB, $limit.NowCapGiB

    if ($Cache -lt $CacheMinGiB) {
        throw "-Cache $Cache GiB e pequeno demais (minimo $CacheMinGiB GiB). Omita -Cache para o modo automatico."
    }
    if ($limit.MaxGiB -lt $CacheMinGiB) {
        throw ("Nao ha memoria livre para um cache fixo agora. $details " +
            'Feche programas pesados (navegador, outros modelos) ou omita -Cache para o modo automatico.')
    }
    if ($Cache -gt $limit.MaxGiB) {
        throw ("-Cache $Cache GiB nao e viavel: o maximo permitido agora e {0:N1} GiB. $details " +
            'Use um valor menor, feche programas para liberar memoria, ou omita -Cache para o modo automatico.') -f $limit.MaxGiB
    }
}

$env:JANAS_MODELS = $modelDirectory
New-Item -ItemType Directory -Force -Path $cacheDirectory | Out-Null
$env:JANAS_CACHE_DIR = $cacheDirectory
if ($PrefillBlock -gt 0) {
    $env:JANAS_PREFILL_BLOCK = "$PrefillBlock"
}
else {
    Remove-Item Env:JANAS_PREFILL_BLOCK -ErrorAction SilentlyContinue
}

try {
    Write-Host "Janas Chat Web ($Model, contexto $Context): http://127.0.0.1:8080/test"
    Write-Host "Cache do Janas (conversas guardadas, perfil dos especialistas): $cacheDirectory"
    if ($PrefillBlock -gt 0) { Write-Host "Bloco do prompt: $PrefillBlock tokens (JANAS_PREFILL_BLOCK)." }
    $serverArguments = @($modelFile.FullName, '--host', '127.0.0.1', '--port', '8080', '--test', '--ctx', "$Context", '--reserve', '6', '--no-mcp', '--no-store')
    if ($Cache -gt 0) {
        # Ponto como separador decimal, qualquer que seja o idioma do Windows.
        $serverArguments += @('--cache', $Cache.ToString([Globalization.CultureInfo]::InvariantCulture))
        Write-Host ('Cache de especialistas fixo: {0:N1} GiB (maximo permitido agora: {1:N1} GiB).' -f $Cache, $limit.MaxGiB)
    }
    else {
        Write-Host 'Cache de especialistas automatico (o Janas escolhe; use -Cache GiB para fixar).'
    }
    if ($ReasoningBudget -ge 0) {
        $serverArguments += @('--reasoning-budget', "$ReasoningBudget")
        Write-Host "Raciocinio limitado a $ReasoningBudget tokens quando o pedido nao diz."
    }
    if ($embeddingFile) {
        $serverArguments += @('--embedding-model', $embeddingFile.FullName)
        Write-Host "Embeddings ligados (/v1/embeddings): $($embeddingFile.Name)"
    }
    if ($Monitor) {
        $serverArguments += '--monitor'
        Write-Host 'Monitor do motor: http://127.0.0.1:8080/monitor'
    }
    $usarGpu = -not $CpuOnly -and -not ($PSBoundParameters.ContainsKey('Gpu') -and -not $Gpu)
    if ($usarGpu) {
        Remove-Item Env:JANAS_GPU -ErrorAction SilentlyContinue
        $env:JANAS_GPU_DEVICE = 'discrete'
        Write-Host 'GPU discreta (padrao); 6 GiB reservados; armazenamento de conversas desativado. -CpuOnly para so a CPU.'
    }
    else {
        $env:JANAS_GPU = '0'
        Remove-Item Env:JANAS_GPU_DEVICE -ErrorAction SilentlyContinue
        $serverArguments += '--no-gpu'
        Write-Host 'CPU-only; 6 GiB reservados; armazenamento de conversas desativado.'
    }

    if ($DryRun) {
        if ($Cache -le 0) { $limit = Get-CacheLimit }
        Write-Host ('Memoria: RAM {0:N1} GiB, disponivel {1:N1} GiB; -Cache maximo agora {2:N1} GiB.' -f $limit.TotalGiB, $limit.AvailableGiB, $limit.MaxGiB)
        Write-Host "Comando (nao executado): $serverExecutable $($serverArguments -join ' ')"
        return
    }

    # A saida do servidor aparece aqui e tambem fica em logs/, para que o motivo
    # de um encerramento inesperado nao se perca junto com a janela.
    $logDirectory = Join-Path $projectRoot 'logs'
    New-Item -ItemType Directory -Force -Path $logDirectory | Out-Null
    $inicio = Get-Date
    $logFile = Join-Path $logDirectory ('janas-server-{0:yyyyMMdd-HHmmss}.log' -f $inicio)
    # Sem --verbose o servidor nao escreve nada por pedido, e o log fica so com
    # o inicio e o fim. O --metrics grava, por pedido, tokens do prompt,
    # andamento da leitura e recusas (contadores e tempos, nunca o texto).
    $metricsFile = Join-Path $logDirectory ('janas-metrics-{0:yyyyMMdd-HHmmss}.jsonl' -f $inicio)
    $serverArguments += @('--verbose', '--metrics', $metricsFile)
    Write-Host "Log do servidor: $logFile"
    Write-Host "Metricas por pedido: $metricsFile"
    $log = New-Object IO.StreamWriter($logFile, $false, (New-Object Text.UTF8Encoding($false)))
    $log.AutoFlush = $true
    $log.WriteLine("Inicio: $(Get-Date -Format s). Comando: $serverExecutable $($serverArguments -join ' ')")

    # Com 'Stop', cada linha do stderr de um executavel nativo redirecionada
    # com 2>&1 viraria um erro que encerra o script no PowerShell 5.1.
    $ErrorActionPreference = 'Continue'
    try {
        & $serverExecutable @serverArguments 2>&1 | ForEach-Object {
            $line = "$_"
            Write-Host $line
            $log.WriteLine($line)
        }
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = 'Stop'
        $os = Get-CimInstance Win32_OperatingSystem
        $log.WriteLine(('Fim: {0:s}. Codigo de saida: {1}. RAM livre {2:N1} GiB; commit livre {3:N1} de {4:N1} GiB.' -f
            (Get-Date), $exitCode, ($os.FreePhysicalMemory / 1MB), ($os.FreeVirtualMemory / 1MB), ($os.TotalVirtualMemorySize / 1MB)))
        $log.Dispose()
    }

    if ($exitCode -ne 0) {
        throw "janas-server terminou com codigo $exitCode. Detalhes em $logFile."
    }
}
finally {
    if ($null -eq $previousModels) {
        Remove-Item Env:JANAS_MODELS -ErrorAction SilentlyContinue
    }
    else {
        $env:JANAS_MODELS = $previousModels
    }

    if ($null -eq $previousGpu) {
        Remove-Item Env:JANAS_GPU -ErrorAction SilentlyContinue
    }
    else {
        $env:JANAS_GPU = $previousGpu
    }

    if ($null -eq $previousGpuDevice) {
        Remove-Item Env:JANAS_GPU_DEVICE -ErrorAction SilentlyContinue
    }
    else {
        $env:JANAS_GPU_DEVICE = $previousGpuDevice
    }

    if ($null -eq $previousCacheDir) {
        Remove-Item Env:JANAS_CACHE_DIR -ErrorAction SilentlyContinue
    }
    else {
        $env:JANAS_CACHE_DIR = $previousCacheDir
    }

    if ($null -eq $previousPrefillBlock) {
        Remove-Item Env:JANAS_PREFILL_BLOCK -ErrorAction SilentlyContinue
    }
    else {
        $env:JANAS_PREFILL_BLOCK = $previousPrefillBlock
    }
}
