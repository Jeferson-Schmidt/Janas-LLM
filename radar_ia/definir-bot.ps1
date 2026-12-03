# Grava o token do bot proprio do radar no .env (RADAR_TELEGRAM_BOT_TOKEN),
# depois de conferir com o getMe do Telegram. O token e digitado oculto e nao
# aparece na tela nem em log.
$ErrorActionPreference = 'Stop'
$envPath = Join-Path $PSScriptRoot '.env'
if (-not (Test-Path $envPath)) { throw "Nao achei $envPath. Rode o setup.ps1 antes." }

$seguro = Read-Host 'Cole o token do bot novo (do BotFather) e tecle Enter' -AsSecureString
$token = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($seguro)).Trim()
if ($token -notmatch '^\d+:[A-Za-z0-9_-]{30,}$') { throw 'Isso nao parece um token de bot (formato 123456:ABC...).' }

try {
    $me = Invoke-RestMethod -Uri "https://api.telegram.org/bot$token/getMe" -TimeoutSec 20
} catch {
    throw 'O Telegram recusou o token (getMe falhou). Confira se copiou inteiro.'
}
Write-Host "Token valido: bot @$($me.result.username) ($($me.result.first_name))."

$linhas = [IO.File]::ReadAllLines($envPath, [Text.Encoding]::UTF8)
$achou = $false
$linhas = $linhas | ForEach-Object {
    if ($_ -match '^\s*RADAR_TELEGRAM_BOT_TOKEN\s*=') { $achou = $true; "RADAR_TELEGRAM_BOT_TOKEN=$token" } else { $_ }
}
if (-not $achou) { $linhas += "RADAR_TELEGRAM_BOT_TOKEN=$token" }
[IO.File]::WriteAllLines($envPath, [string[]]$linhas, (New-Object Text.UTF8Encoding $false))
Write-Host 'Gravado no .env do radar (RADAR_TELEGRAM_BOT_TOKEN). Volte ao Claude e avise.'
