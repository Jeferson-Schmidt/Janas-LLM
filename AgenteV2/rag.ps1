<#
.SYNOPSIS
    Indexa e consulta os documentos do RAG do agente (Chroma em AgenteV2\.rag).

.DESCRIPTION
    Pre-requisito: o janas-server rodando com o modelo de embeddings:
        .\scripts\run-chat-web.ps1 -Model qwen3-next-80b-a3b-q -Embeddings

    Exemplos:
        .\AgenteV2\rag.ps1 indexar "C:\Users\Eu\Documents\Contratos"
        .\AgenteV2\rag.ps1 indexar "D:\Projetos\CarSell" --forcar
        .\AgenteV2\rag.ps1 perguntar "qual o prazo de rescisao do contrato?"
        .\AgenteV2\rag.ps1 buscar "prazo de rescisao"   (so os trechos, sem resposta)
        .\AgenteV2\rag.ps1 listar
        .\AgenteV2\rag.ps1 remover "C:\Users\Eu\Documents\Contratos"

    Indexar de novo a mesma pasta so processa os arquivos que mudaram
    (--forcar processa todos). Arquivos apagados do disco continuam no indice
    ate serem removidos com 'remover'.

    Outro servidor: defina JANAS_BASE_URL antes (padrao http://127.0.0.1:8080/v1).
#>

# Sem bloco param() de proposito: tudo vai para $args, na ordem digitada.
# (Um parametro como -BaseUrl roubava a primeira palavra, 'indexar'.)

$ErrorActionPreference = 'Stop'
$agentRoot = $PSScriptRoot
$venvPython = Join-Path $agentRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $venvPython)) {
    throw 'Ambiente virtual nao encontrado. Rode primeiro: .\setup-agent.ps1'
}

# "D:\pasta\" chegaria ao Python como D:\pasta" (o \" vira aspa literal na
# linha de comando do Windows): tira a barra final antes de repassar.
$argumentos = @($args | ForEach-Object { "$_" -replace '[\\/]+$', '' })

$previousBaseUrl = $env:JANAS_BASE_URL
if (-not $env:JANAS_BASE_URL) { $env:JANAS_BASE_URL = 'http://127.0.0.1:8080/v1' }
try {
    & $venvPython (Join-Path $agentRoot 'rag.py') @argumentos
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
finally {
    $env:JANAS_BASE_URL = $previousBaseUrl
}
