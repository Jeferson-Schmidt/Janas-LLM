"""
Configuração do agente Janas v2. Tudo que vale a pena ajustar fica aqui.

Cada valor pode ser trocado editando este arquivo ou, quando indicado, por
variável de ambiente (útil para não editar código).
"""

from __future__ import annotations

import os
import secrets
from pathlib import Path

AGENT_DIR = Path(__file__).resolve().parent


def _env_int(nome: str, padrao: int) -> int:
    try:
        return int(os.environ.get(nome, padrao))
    except ValueError:
        return padrao


# --------------------------------------------------------------------------
# Contexto e tokens
# --------------------------------------------------------------------------

# Tamanho de contexto que o agente considera disponível. Se o janas-server
# foi iniciado com um --ctx menor, o agente usa o menor dos dois (o servidor
# informa o tamanho real em cada resposta).
CONTEXT_WINDOW = _env_int("JANAS_CONTEXT_WINDOW", 65535)

# Ao passar desta fração do contexto, a conversa é compactada automaticamente
# (o modelo resume a conversa e ela recomeça a partir do resumo).
COMPACT_AT = 0.85

# Máximo de tokens que a resposta final pode gerar e que o resumo da
# compactação pode ter.
ANSWER_MAX_TOKENS = 1500
COMPACT_MAX_TOKENS = 700

TEMPERATURE = 0.3

# Raciocínio (reasoning) ligado por padrão? Pode ser trocado pela interface.
THINK_DEFAULT = os.environ.get("JANAS_THINK", "off").strip().lower() == "on"

# Trava de segurança: chamadas de ferramenta seguidas por pergunta.
MAX_TOOL_ROUNDS = 3

# Velocidade (tokens/s) no painel: chamadas menores que isso ficam fora da
# média, porque o custo fixo de cada chamada distorce a taxa (17 tokens lidos
# em 1,6 s dariam "10 tok/s" num modelo que lê a ~50).
RATE_MIN_READ_TOKENS = 200
RATE_MIN_GEN_TOKENS = 16

# Velocidade acumulada por modelo (sobrevive a reinícios; zera pela interface).
STATS_FILE = AGENT_DIR / ".stats.json"


# --------------------------------------------------------------------------
# Conexão com o janas-server (rodando em outro terminal)
# --------------------------------------------------------------------------

JANAS_BASE_URL = os.environ.get("JANAS_BASE_URL", "http://127.0.0.1:8080/v1")
JANAS_API_KEY = os.environ.get("JANAS_API_KEY", "not-needed")

# Vazio = descobre sozinho pelo GET /v1/models (o modelo que o servidor carregou).
JANAS_MODEL = os.environ.get("JANAS_MODEL", "")

# Opcional: outro servidor só para os resumos de página. Vazio = o mesmo.
SUMMARY_BASE_URL = os.environ.get("JANAS_SUMMARY_BASE_URL", "") or JANAS_BASE_URL
SUMMARY_MODEL = os.environ.get("JANAS_SUMMARY_MODEL", "")

# Tempo máximo esperando o modelo (CPU com prompt longo pode demorar).
MODEL_TIMEOUT_SECONDS = 900


# --------------------------------------------------------------------------
# Pesquisa e scraping
# --------------------------------------------------------------------------

PAGES_PER_SEARCH = 3        # páginas lidas e resumidas por pesquisa (mínimo pedido: 3)
SEARCH_RESULTS = 8          # resultados pedidos à busca (sobra para quando uma página falha)
SEARCH_REGION = "br-pt"     # região do DuckDuckGo ("wt-wt" = sem região)
SEARCH_TIMEOUT_SECONDS = 10

FETCH_TIMEOUT_SECONDS = 12
FETCH_MAX_BYTES = 3_000_000  # páginas maiores são cortadas no download

# Se o texto extraído da versão estática tiver menos que isso, a página é
# considerada dinâmica (montada por JavaScript) e é aberta no Chromium.
DYNAMIC_MIN_CHARS = 800
DYNAMIC_ENABLED = True
DYNAMIC_TIMEOUT_SECONDS = 20

# Filtro feito sem LLM antes do resumo: a página é quebrada em trechos e só
# os trechos mais relevantes para a pergunta vão para o modelo.
CHUNK_CHARS = 700
CHARS_PER_PAGE = 3000       # ~800 tokens por página enviados ao resumo

# True: as páginas filtradas são resumidas numa chamada à parte e só o resumo
# entra na conversa (ocupa pouco contexto). False ("modo direto"): os trechos
# filtrados entram direto na conversa, sem a chamada de resumo. Medido neste
# PC (35B, CPU), o modo direto economiza ~30-40 s por pesquisa, porque o
# resumo precisa ler as páginas E escrever o resumo (geração ~10 tok/s), mas
# ocupa ~4x mais contexto por pesquisa.
SUMMARIZE_PAGES = True

SUMMARY_MAX_TOKENS = 350
SUMMARY_TEMPERATURE = 0.1

# Ferramenta fetch_url (link passado pelo usuário): o texto do endereço entra
# direto na conversa, sem resumo. Acima deste tamanho, só os trechos mais
# relevantes para a pergunta (~4 mil tokens no limite).
FETCH_URL_MAX_CHARS = 16000

# Páginas já baixadas e pesquisas já resumidas ficam em cache por este tempo.
CACHE_TTL_SECONDS = 3600


# --------------------------------------------------------------------------
# Documentos do usuário (RAG): ferramenta buscar_documentos e rag.py
# --------------------------------------------------------------------------

# Índice vetorial (Chroma). Apagar a pasta zera o índice; reindexar recria.
RAG_DIR = AGENT_DIR / ".rag"
RAG_COLLECTION = "documentos"

# Vazio = o modelo do /v1/models com "embed" no nome (o janas-server precisa
# ter sido iniciado com --embedding-model; ver run-chat-web.ps1 -Embeddings).
# Trocar de modelo de embeddings exige indexar tudo de novo.
EMBED_MODEL = os.environ.get("JANAS_EMBED_MODEL", "")
RAG_EMBED_BATCH = 16

# Texto (PDF, Word, Markdown): trechos de ~400 tokens com sobreposição, para
# que uma ideia cortada no meio apareça inteira em um dos dois trechos.
RAG_CHUNK_CHARS = 1500
RAG_CHUNK_OVERLAP = 200
# Código: blocos de linhas.
RAG_CODE_LINES = 60
RAG_CODE_OVERLAP_LINES = 10
RAG_MAX_FILE_MB = 50

# Trechos encontrados por busca.
RAG_TOP_K = 6
# Cada trecho encontrado vem com N vizinhos de cada lado, do mesmo arquivo,
# para o modelo ler o parágrafo/seção inteira e não um pedaço cortado.
# Trechos vizinhos que se encostam viram um bloco só. 0 = só o trecho.
RAG_NEIGHBORS = 1
# Teto do texto enviado ao modelo por busca (~24 mil caracteres = ~6-7 mil
# tokens). Os blocos menos parecidos ficam de fora quando passa disso.
RAG_MAX_CONTEXT_CHARS = 24000
# Blocos muito menos parecidos que o melhor são descartados: ficam os que têm
# similaridade >= max(RAG_MIN_SIMILARITY, melhor - RAG_MAX_GAP). O melhor
# sempre fica. Medido com o Qwen3-Embedding-0.6B: trechos que respondem à
# pergunta dão ~0,6-0,8; trechos sem relação, ~0,3-0,45 (diferença de 0,24
# ou mais nos testes).
RAG_MIN_SIMILARITY = 0.30
RAG_MAX_GAP = 0.20
RAG_QUERY_INSTRUCTION = "Given a question, retrieve passages from the user's documents that answer it"


# --------------------------------------------------------------------------
# Debate entre agentes (ferramenta debater do MCP e debate.py)
# --------------------------------------------------------------------------

# Rodadas: proponente -> crítico -> juiz. Para quando o juiz aprova ou as
# rodadas acabam. Cada rodada são 3 chamadas ao modelo (~1 min cada no 80B
# em CPU), por isso o timeout do Cline precisa ser alto (configurar-cline.ps1).
DEBATE_MAX_ROUNDS = 3
DEBATE_ROUNDS_LIMIT = 10         # teto do parâmetro max_rodadas (MCP) e do seletor da interface web
# Tamanho máximo de cada fala, em tokens gerados.
DEBATE_PROPOSAL_TOKENS = 2000
DEBATE_CRITIC_TOKENS = 800
# O JSON do juiz cortado no meio não se lê: se acontecer, ele é chamado de
# novo uma vez com o dobro deste limite.
DEBATE_JUDGE_TOKENS = 900
# Nota mínima (0-10) para o juiz poder aprovar.
DEBATE_APPROVAL_SCORE = 8
# Contexto extra passado pelo cliente (código, requisitos), cortado aqui.
DEBATE_CONTEXT_MAX_CHARS = 20000
# Correções exigidas pelo juiz, acumuladas entre rodadas (as mais recentes
# ficam se passar disso).
DEBATE_MAX_REQUIREMENTS = 15
DEBATE_TEMPERATURE = 0.4

# --------------------------------------------------------------------------
# Planilhas anexadas no chat web (planilha.py)
# --------------------------------------------------------------------------

# Rodadas de ferramenta a mais quando há planilha anexada (a análise costuma
# pedir várias consultas: filtrar, agrupar, estatísticas...).
PLANILHA_EXTRA_ROUNDS = 3
# Anexos por conversa (cada um fica na memória até "Nova conversa").
PLANILHA_MAX_ARQUIVOS = 5


# --------------------------------------------------------------------------
# Interface web e acesso externo
# --------------------------------------------------------------------------

# 127.0.0.1 basta para o túnel do Tailscale (ele roda neste mesmo PC). Use
# 0.0.0.0 só se quiser acessar diretamente de outro aparelho da rede local.
AGENT_HOST = os.environ.get("JANAS_AGENT_HOST", "127.0.0.1")
AGENT_PORT = _env_int("JANAS_AGENT_PORT", 8090)

# Uma conversa por navegador; conversas paradas por mais tempo que isso são
# descartadas. O limite acompanha o --keep 8 padrão do janas-server, que
# mantém em cache até 8 conversas além da atual.
MAX_SESSIONS = 8
SESSION_IDLE_SECONDS = 6 * 3600

TOKEN_FILE = AGENT_DIR / ".token"


def get_access_token() -> str:
    """
    Token de acesso da interface web.

    Ordem: variável de ambiente JANAS_AGENT_TOKEN; senão o arquivo .token
    desta pasta; senão gera um token aleatório e grava em .token.
    Para trocar o token, apague o .token (ou defina a variável) e reinicie.
    """
    token = os.environ.get("JANAS_AGENT_TOKEN", "").strip()
    if token:
        return token
    if TOKEN_FILE.exists():
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if token:
            return token
    token = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(token, encoding="utf-8")
    return token
