# Campanha de testes do Janas. Uso:
#   campanha.ps1 -Fase bench  -Modelo qwen3.6-35b-a3b -Blocos 0,2048,1024
#   campanha.ps1 -Fase server -Modelo qwen3.6-35b-a3b -Arquivo <jns> -Bloco 2048
param(
    [ValidateSet('bench', 'server', 'hard')][string]$Fase,
    [string]$Modelo,
    [int[]]$Blocos = @(0),
    [string]$Arquivo = '',
    [int]$Bloco = 0,
    [int]$Prompt = 2048,
    [string]$Esforco = 'low'
)
$ErrorActionPreference = 'Stop'
$root = 'D:\Janas LLM'
$out = 'E:\Temp\claude\s\326664203971\scratchpad\quality\out'
$py = Join-Path $root 'AgenteV2\.venv\Scripts\python.exe'
$q = 'E:\Temp\claude\s\326664203971\scratchpad\quality'
New-Item -ItemType Directory -Force -Path $out | Out-Null
$caches = @(14, 13, 12)

function Log($m) {
    $l = "[{0:HH:mm:ss}] $m" -f (Get-Date); Write-Host $l
    for ($i = 0; $i -lt 10; $i++) {
        try { [IO.File]::AppendAllText("$out\campanha.log", "$l`r`n"); break } catch { Start-Sleep -Milliseconds 300 }
    }
}

function FreeGiB { (Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory).AvailableMBytes / 1024 }

if ($Fase -eq 'bench') {
    foreach ($b in $Blocos) {
        $feito = $false
        foreach ($c in $caches) {
            $tag = "bench_{0}_b{1}_c{2}" -f $Modelo, $b, $c
            Log ("{0}: inicio (RAM livre {1:N1} GiB)" -f $tag, (FreeGiB))
            $t0 = Get-Date
            $rc = 0
            try {
                & "$root\scripts\run-benchmark.ps1" -Model $Modelo -Cache $c -PrefillBlock $b -Extra @('--prompt', "$Prompt", '--gen', '128', '--rounds', '2') *> "$out\$tag.txt"
            }
            catch {
                $rc = 1
                Add-Content -Path "$out\$tag.txt" -Value "ERRO: $_"
            }
            Log ("{0}: fim, codigo {1}, {2:N0} s" -f $tag, $rc, ((Get-Date) - $t0).TotalSeconds)
            if ($rc -eq 0) { $feito = $true; break }
            Log "$tag falhou; tentando cache menor"
        }
        if (-not $feito) { Log "bench $Modelo bloco ${b}: falhou com 14, 13 e 12 GiB" }
    }
    return
}

# ---- fase server: velocidade antes/depois da calibracao + qualidade ----
$exe = Join-Path $root 'bin\janas\janas-server.exe'
$env:JANAS_MODELS = Join-Path $root 'models'
$env:JANAS_CACHE_DIR = Join-Path $root 'cache\janas'
$env:JANAS_GPU_DEVICE = 'discrete'
Remove-Item Env:JANAS_GPU -ErrorAction SilentlyContinue
if ($Bloco -gt 0) { $env:JANAS_PREFILL_BLOCK = "$Bloco" } else { Remove-Item Env:JANAS_PREFILL_BLOCK -ErrorAction SilentlyContinue }

function Get-Json($path, $method = 'GET') {
    try { Invoke-RestMethod -Uri "http://127.0.0.1:8080$path" -Method $method -TimeoutSec 30 } catch { $null }
}

$proc = $null
foreach ($c in $caches) {
    $tag = "{3}_{0}_b{1}_c{2}" -f $Modelo, $Bloco, $c, ($(if ($Fase -eq 'hard') { "hard_$Esforco" } else { 'server' }))
    $metrics = "$out\$tag.metrics.jsonl"
    Log ("{0}: iniciando (RAM livre {1:N1} GiB)" -f $tag, (FreeGiB))
    $sargs = @("`"$Arquivo`"", '--host', '127.0.0.1', '--port', '8080', '--ctx', '16384', '--reserve', '6',
        '--cache', "$c", '--no-mcp', '--no-store', '--verbose', '--metrics', "`"$metrics`"")
    $proc = Start-Process -FilePath $exe -ArgumentList $sargs -PassThru -NoNewWindow `
        -RedirectStandardError "$out\$tag.log" -RedirectStandardOutput "$out\$tag.stdout"
    $ok = $false
    for ($i = 0; $i -lt 180; $i++) {
        Start-Sleep 2
        if ($proc.HasExited) { break }
        if (Get-Json '/v1/models') { $ok = $true; break }
    }
    if ($ok) { break }
    Log "$tag nao subiu (codigo $($proc.ExitCode)); tentando cache menor"
    if (-not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    $proc = $null
}
if (-not $proc) { Log "server $Modelo falhou com 14, 13 e 12 GiB"; return }

try {
    Log "$tag pronto; 90 s para o cache encher"
    if ($Fase -eq 'hard') {
        Start-Sleep 60
        $env:QSET = 'questions_hard'; $env:QMAXTOK = '16384'
        & $py -I "$q\run_quality.py" $Modelo "$out\$tag.quality.json" $Esforco *> "$out\$tag.quality.txt"
        Remove-Item Env:QSET, Env:QMAXTOK -ErrorAction SilentlyContinue
        Log ("dificil: " + (Get-Content "$out\$tag.quality.txt" -Tail 1))
        return
    }
    Start-Sleep 90
    $cal0 = Get-Json '/janas/calibration'
    Log ("calibracao antes: tuned={0}" -f $cal0.tuned)
    $before = & $py -I "$q\probe.py" "$Modelo-antes" $metrics 3
    Set-Content "$out\$tag.probe_antes.json" $before -Encoding UTF8
    Log "probe antes: ok"

    $t0 = Get-Date
    Get-Json '/janas/calibration/retune' 'POST' | Out-Null
    # a calibracao roda antes do proximo pedido: um pedido pequeno a dispara
    $job = Start-Job { $b = '{"model":"x","messages":[{"role":"user","content":"Diga ok."}],"max_tokens":8,"reasoning_effort":"none"}'
        try { Invoke-RestMethod -Uri 'http://127.0.0.1:8080/v1/chat/completions' -Method Post -Body $b -ContentType 'application/json' -TimeoutSec 7200 } catch {} }
    while ($true) {
        Start-Sleep 15
        $cal = Get-Json '/janas/calibration'
        $done = $cal -and -not $cal.running -and $cal.tuned -ge 2
        if ($done -or ((Get-Date) - $t0).TotalMinutes -ge 90) { break }
        if ($cal -and $cal.running) { Log ("calibrando: {0:P0}" -f $cal.fraction) }
    }
    Wait-Job $job -Timeout 600 | Out-Null; Remove-Job $job -Force
    $cal | ConvertTo-Json -Depth 6 | Set-Content "$out\$tag.calibracao.json" -Encoding UTF8
    Log ("calibracao: tuned={0}, {1:N0} s" -f $cal.tuned, ((Get-Date) - $t0).TotalSeconds)

    $after = & $py -I "$q\probe.py" "$Modelo-depois" $metrics 3
    Set-Content "$out\$tag.probe_depois.json" $after -Encoding UTF8
    Log "probe depois: ok"

    & $py -I "$q\run_quality.py" $Modelo "$out\$tag.quality.json" $Esforco *> "$out\$tag.quality.txt"
    Log ("qualidade: " + (Get-Content "$out\$tag.quality.txt" -Tail 1))
}
finally {
    if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force }
    Start-Sleep 5
    Log "$tag encerrado"
}
