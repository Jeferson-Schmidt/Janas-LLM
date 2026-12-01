<#
.SYNOPSIS
    Publica a interface web do agente (porta 8090) num endereco fixo pelo Tailscale.

.DESCRIPTION
    O endereco e https://<nome-do-pc>.<sua-tailnet>.ts.net e nao muda entre
    reinicios, ao contrario do tunel rapido do cloudflared.

    Sem -Publico (padrao): Tailscale Serve. So acessam os aparelhos conectados
    a sua conta do Tailscale, e o agente ainda pede o token.
    Com -Publico: Tailscale Funnel. Qualquer pessoa na internet alcanca o
    endereco, e o token do agente passa a ser a unica protecao.

    A configuracao fica gravada no Tailscale e volta sozinha depois de
    reiniciar o PC. O agente precisa estar rodando para o endereco responder.

.PARAMETER Port
    Porta local do agente. Padrao 8090. A 8080 (janas-server, sem senha) e recusada.

.PARAMETER Publico
    Usa o Funnel (acesso pela internet) em vez do Serve (so sua tailnet).

.PARAMETER Parar
    Desliga o Serve e o Funnel deste PC.

.PARAMETER Status
    Mostra o que o Tailscale esta publicando agora.
#>

param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8090,
    [switch]$Publico,
    [switch]$Parar,
    [switch]$Status
)

$ErrorActionPreference = 'Stop'

$tailscale = (Get-Command tailscale -ErrorAction SilentlyContinue).Source
if (-not $tailscale) {
    $instalado = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
    if (Test-Path -LiteralPath $instalado) { $tailscale = $instalado }
}
if (-not $tailscale) {
    throw 'Tailscale nao encontrado. Instale com "winget install --id Tailscale.Tailscale" e entre na sua conta.'
}

function Invoke-Tailscale {
    & $tailscale @args
    if ($LASTEXITCODE -ne 0) {
        throw "tailscale $($args -join ' ') terminou com codigo $LASTEXITCODE."
    }
}

if ($Status) {
    Invoke-Tailscale serve status
    return
}

if ($Parar) {
    # Limpa toda a configuracao de Serve e Funnel deste PC, nao so a do agente.
    Invoke-Tailscale serve reset
    Write-Host 'Serve e Funnel desligados. O agente continua acessivel em http://127.0.0.1:8090 neste PC.'
    return
}

if ($Port -eq 8080) {
    throw 'A porta 8080 e o janas-server, que nao pede senha. Publique o agente (8090), que exige token.'
}

$estado = & $tailscale status --json | ConvertFrom-Json
if ($estado.BackendState -ne 'Running') {
    throw "O Tailscale nao esta conectado (estado: $($estado.BackendState)). Abra o Tailscale, entre na sua conta e rode de novo."
}
if (-not $estado.CertDomains) {
    throw ('Os certificados HTTPS estao desligados na sua tailnet. Ative "HTTPS Certificates" em ' +
        'https://login.tailscale.com/admin/dns e rode de novo.')
}
$nome = $estado.Self.DNSName.TrimEnd('.')

try {
    Invoke-WebRequest -UseBasicParsing -TimeoutSec 3 "http://127.0.0.1:$Port/login" | Out-Null
}
catch {
    Write-Warning "Nada respondeu em http://127.0.0.1:$Port. O endereco fica configurado, mas so funciona com o agente rodando (.\AgenteV2\run-agent-web.ps1)."
}

# Comeca do zero para nao sobrar um Funnel ligado ao trocar para o modo privado.
Invoke-Tailscale serve reset
if ($Publico) {
    Invoke-Tailscale funnel --bg "http://127.0.0.1:$Port"
    $modo = 'PUBLICO (Funnel): qualquer pessoa na internet alcanca o endereco; o token e a unica protecao.'
}
else {
    Invoke-Tailscale serve --bg "http://127.0.0.1:$Port"
    $modo = 'privado (Serve): so aparelhos conectados a sua conta do Tailscale.'
}

Write-Host ''
Write-Host "Endereco fixo: https://$nome/"
Write-Host "Acesso: $modo"
Write-Host "Primeiro acesso em cada aparelho: https://$nome/?token=<token do agente>"
Write-Host 'O token aparece no terminal do agente e fica em AgenteV2\.token.'
Write-Host 'Para desligar: .\scripts\tunnel-tailscale.ps1 -Parar'
