<#
.SYNOPSIS
    Cria o ambiente virtual do agente de editais (.venv nesta pasta) e instala
    as dependencias SOMENTE dentro dele. Nao usa nem altera o venv do AgenteV2.

.DESCRIPTION
    Roda uma vez (ou de novo para atualizar). Precisa de Python 3.10+ no PATH
    como "py" ou "python". Tambem cria o .env a partir do .env.example.
#>

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$venvPath = Join-Path $root '.venv'
$requirements = Join-Path $root 'requirements.txt'

function Resolve-PythonLauncher {
    foreach ($candidate in @('py', 'python')) {
        if (Get-Command $candidate -ErrorAction SilentlyContinue) { return $candidate }
    }
    throw 'Python nao encontrado no PATH. Instale o Python 3.10+ (python.org) antes de continuar.'
}

if (Test-Path -LiteralPath $venvPath) {
    Write-Host "Ambiente virtual ja existe em $venvPath -- atualizando dependencias."
}
else {
    $pythonLauncher = Resolve-PythonLauncher
    Write-Host "Criando ambiente virtual em $venvPath ..."
    & $pythonLauncher -m venv $venvPath
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao criar o ambiente virtual.' }
}

$venvPython = Join-Path $venvPath 'Scripts\python.exe'
Write-Host 'Atualizando o pip dentro do venv...'
& $venvPython -m pip install --upgrade pip --quiet
$pipLine = & $venvPython -m pip --version | Select-String '^pip (\d+\.\d+)' | Select-Object -First 1
if ([version]$pipLine.Matches[0].Groups[1].Value -lt [version]'24.2') {
    # Avast/antivirus com inspecao de HTTPS: o pip antigo nao le o repositorio
    # de certificados do Windows. Exporta as raizes para um PEM temporario so
    # para atualizar o pip (o novo le o repositorio sozinho). TLS continua ligado.
    Write-Host 'Falha de certificado; tentando com as raizes confiaveis do Windows...'
    $bundle = Join-Path ([IO.Path]::GetTempPath()) 'concursos-agent-roots.pem'
    $exportRoots = @'
import ssl, sys
pems = [ssl.DER_cert_to_PEM_cert(cert) for store in ("ROOT", "CA")
        for cert, encoding, _ in ssl.enum_certificates(store) if encoding == "x509_asn"]
open(sys.argv[1], "w").write("".join(pems))
'@
    $exportRoots | & $venvPython - $bundle
    try {
        & $venvPython -m pip install --upgrade pip --quiet --cert $bundle
        if ($LASTEXITCODE -ne 0) { throw 'Falha ao atualizar o pip.' }
    }
    finally {
        Remove-Item -LiteralPath $bundle -ErrorAction SilentlyContinue
    }
}

Write-Host 'Instalando dependencias dentro do venv...'
& $venvPython -m pip install -r $requirements
if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar dependencias.' }

$envFile = Join-Path $root '.env'
if (-not (Test-Path -LiteralPath $envFile)) {
    Copy-Item -LiteralPath (Join-Path $root '.env.example') -Destination $envFile
    Write-Host 'Criado .env a partir do .env.example: preencha TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID.'
}

Write-Host ''
Write-Host 'Pronto. Proximos passos:'
Write-Host '  .\run-web.ps1      interface web em http://127.0.0.1:8091'
Write-Host '  .\run-daily.ps1    uma execucao agora (inicia o janas-server se precisar)'
Write-Host '  .\registrar-tarefa.ps1 -Horario 03:00   agenda a execucao diaria'
