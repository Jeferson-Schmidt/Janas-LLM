<#
.SYNOPSIS
    Interface web do agente de editais em http://127.0.0.1:8091 (so neste PC).

.DESCRIPTION
    Mostra o endereco com o token no inicio. Para executar pelo botao da
    interface, o janas-server precisa estar ligado em outra janela.
#>

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$venvPython = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) { throw 'Ambiente virtual nao encontrado. Rode primeiro: .\setup.ps1' }

Push-Location $root
try {
    & $venvPython -m src.web
}
finally {
    Pop-Location
}
