"""
RAG: busca nos documentos do usuário por embeddings, guardados num Chroma local.

  Indexar (uma vez, e de novo quando os arquivos mudarem):
      arquivo -> texto (PDF, Word, texto/Markdown, código) -> trechos
      -> embeddings no janas-server (/v1/embeddings) -> Chroma em AgenteV2/.rag

  Buscar (ferramenta buscar_documentos do agente e do MCP):
      pergunta -> embedding -> trechos mais parecidos -> entram na conversa
      como dado, com a fonte (arquivo, página ou linha) de cada um.

O janas-server precisa ter sido iniciado com o modelo de embeddings:
    .\\scripts\\run-chat-web.ps1 -Model ... -Embeddings

Uso pela linha de comando (ou pelo rag.ps1, que usa o Python do venv):
    python rag.py indexar <arquivo ou pasta> [...]
    python rag.py perguntar "pergunta"   (busca + resposta do modelo, com fontes)
    python rag.py buscar "pergunta"      (só os trechos encontrados, sem modelo)
    python rag.py listar
    python rag.py remover <arquivo ou pasta>
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable, Iterator

import config
from janas_client import main_client
from research import ResearchResult

Emit = Callable[[dict], Awaitable[None]]


# --------------------------------------------------------------------------
# Tipos de arquivo
# --------------------------------------------------------------------------

TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".rst", ".csv", ".log"}
CODE_EXTENSIONS = {
    ".py", ".cs", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".go", ".rs", ".c", ".h",
    ".cpp", ".hpp", ".php", ".rb", ".swift", ".sql", ".ps1", ".psm1", ".sh", ".bat",
    ".html", ".css", ".scss", ".vue", ".json", ".yaml", ".yml", ".toml", ".xml", ".ini",
}
SUPPORTED = TEXT_EXTENSIONS | CODE_EXTENSIONS | {".pdf", ".docx"}

# Pastas que nunca são indexadas: dependências, saídas de build, o próprio
# índice. A pasta downloads/ do projeto também fica de fora.
SKIP_DIR_NAMES = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__", "bin", "obj",
    "dist", "build", ".rag", ".idea", ".vs", ".vscode", ".mypy_cache", ".pytest_cache",
}
SKIP_DIRS = {(config.AGENT_DIR.parent / "downloads").resolve(), (config.AGENT_DIR.parent / "models").resolve()}


@dataclass
class Chunk:
    text: str
    where: str   # "p. 3", "linhas 120-180" ou ""


# --------------------------------------------------------------------------
# Extração de texto
# --------------------------------------------------------------------------

def _read_text(caminho: Path) -> str:
    dados = caminho.read_bytes()
    for codificacao in ("utf-8-sig", "cp1252"):
        try:
            return dados.decode(codificacao)
        except UnicodeDecodeError:
            continue
    return dados.decode("utf-8", errors="replace")


def _pdf_pages(caminho: Path) -> list[str]:
    from pypdf import PdfReader

    leitor = PdfReader(str(caminho))
    return [(pagina.extract_text() or "") for pagina in leitor.pages]


def _docx_text(caminho: Path) -> str:
    import docx

    documento = docx.Document(str(caminho))
    # Títulos do Word viram "# título", para a divisão por seções valer também aqui.
    partes = []
    for p in documento.paragraphs:
        estilo = (p.style.name if p.style is not None else "").lower()
        eh_titulo = estilo.startswith(("heading", "título", "titulo", "title")) and p.text.strip()
        partes.append(f"# {p.text.strip()}" if eh_titulo else p.text)
    for tabela in documento.tables:
        for linha in tabela.rows:
            partes.append(" | ".join(c.text.strip() for c in linha.cells))
    return "\n".join(partes)


# --------------------------------------------------------------------------
# Divisão em trechos
# --------------------------------------------------------------------------

def _overlap_tail(texto: str, tamanho: int) -> str:
    """O fim do trecho anterior, começando numa palavra inteira."""
    if tamanho <= 0 or len(texto) <= tamanho:
        return ""
    cauda = texto[-tamanho:]
    espaco = cauda.find(" ")
    return cauda[espaco + 1:] if espaco >= 0 else cauda


def split_prose(texto: str) -> list[str]:
    """Trechos de ~RAG_CHUNK_CHARS, por parágrafos e frases, com sobreposição."""
    limite, sobra = config.RAG_CHUNK_CHARS, config.RAG_CHUNK_OVERLAP
    unidades: list[str] = []
    for paragrafo in (p.strip() for p in re.split(r"\n\s*\n|\n", texto)):
        if not paragrafo:
            continue
        if len(paragrafo) <= limite:
            unidades.append(paragrafo)
            continue
        for frase in re.split(r"(?<=[.!?;])\s+", paragrafo):
            # Frase sem pontuação maior que o limite: corte seco.
            unidades.extend(frase[i:i + limite] for i in range(0, len(frase), limite))

    trechos, atual = [], ""
    for unidade in unidades:
        if atual and len(atual) + len(unidade) + 1 > limite:
            trechos.append(atual)
            atual = _overlap_tail(atual, sobra)
        atual = f"{atual}\n{unidade}" if atual else unidade
    if atual.strip():
        trechos.append(atual)
    return trechos


def split_code(texto: str) -> list[Chunk]:
    """Blocos de RAG_CODE_LINES linhas, com sobreposição, marcando as linhas."""
    linhas = texto.splitlines()
    passo = max(1, config.RAG_CODE_LINES - config.RAG_CODE_OVERLAP_LINES)
    blocos = []
    for inicio in range(0, len(linhas), passo):
        fim = min(len(linhas), inicio + config.RAG_CODE_LINES)
        bloco = "\n".join(linhas[inicio:fim])
        # Linhas muito longas (minificado, JSON numa linha só) estouram o trecho.
        bloco = bloco[: config.RAG_CHUNK_CHARS * 2]
        if bloco.strip():
            blocos.append(Chunk(bloco, f"linhas {inicio + 1}-{fim}"))
        if fim == len(linhas):
            break
    return blocos


_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")


def split_sections(texto: str) -> list[Chunk]:
    """
    Markdown e Word: divide primeiro pelos títulos e depois em trechos. Cada
    trecho guarda o título da sua seção ("seção: 2. Manutenção"), que vai
    junto no embedding e aparece na citação. Trechos nunca misturam seções.
    """
    secoes: list[tuple[str, list[str]]] = [("", [])]
    for linha in texto.splitlines():
        titulo = _HEADING.match(linha)
        if titulo:
            secoes.append((titulo.group(1).strip()[:80], [linha]))
        else:
            secoes[-1][1].append(linha)
    trechos = []
    for titulo, linhas in secoes:
        onde = f"seção: {titulo}" if titulo else ""
        trechos.extend(Chunk(t, onde) for t in split_prose("\n".join(linhas)))
    return trechos


def extract_chunks(caminho: Path) -> list[Chunk]:
    ext = caminho.suffix.lower()
    if ext == ".pdf":
        trechos = []
        for numero, pagina in enumerate(_pdf_pages(caminho), start=1):
            trechos.extend(Chunk(t, f"p. {numero}") for t in split_prose(pagina))
        return trechos
    if ext == ".docx":
        return split_sections(_docx_text(caminho))
    if ext in (".md", ".markdown"):
        return split_sections(_read_text(caminho))
    if ext in CODE_EXTENSIONS:
        return split_code(_read_text(caminho))
    return [Chunk(t, "") for t in split_prose(_read_text(caminho))]


def iter_files(alvo: Path) -> Iterator[Path]:
    alvo = alvo.resolve()
    if alvo.is_file():
        if alvo.suffix.lower() in SUPPORTED:
            yield alvo
        return
    for item in sorted(alvo.iterdir()):
        if item.is_dir():
            if item.name in SKIP_DIR_NAMES or item.resolve() in SKIP_DIRS:
                continue
            yield from iter_files(item)
        elif item.suffix.lower() in SUPPORTED:
            yield item


# --------------------------------------------------------------------------
# Embeddings (janas-server) e banco vetorial (Chroma)
# --------------------------------------------------------------------------

_embed_model = config.EMBED_MODEL
_collection = None

# Sobe quando a divisão em trechos muda: arquivos indexados numa versão
# anterior são refeitos na próxima indexação, mesmo sem terem mudado.
# 2: seções do Markdown/Word no trecho e no embedding.
INDEX_VERSION = 2


async def _embedding_model() -> str:
    """O id do modelo de embeddings no /v1/models (o que tiver 'embed' no nome)."""
    global _embed_model
    if not _embed_model:
        modelos = await main_client.api.models.list()
        ids = [m.id for m in modelos.data]
        candidatos = [i for i in ids if "embed" in i.lower()]
        if not candidatos:
            raise RuntimeError(
                "o janas-server não tem modelo de embeddings carregado. Reinicie-o com "
                ".\\scripts\\run-chat-web.ps1 ... -Embeddings"
            )
        _embed_model = candidatos[0]
    return _embed_model


async def embed(textos: list[str]) -> list[list[float]]:
    modelo = await _embedding_model()
    vetores: list[list[float]] = []
    for i in range(0, len(textos), config.RAG_EMBED_BATCH):
        lote = textos[i:i + config.RAG_EMBED_BATCH]
        # O servidor atende um pedido por vez: entra na mesma fila do chat.
        async with main_client.lock:
            resposta = await main_client.api.embeddings.create(model=modelo, input=lote)
        vetores.extend(d.embedding for d in sorted(resposta.data, key=lambda d: d.index))
    return vetores


def query_text(pergunta: str) -> str:
    """O Qwen3-Embedding espera uma instrução antes da pergunta (os trechos vão sem)."""
    return f"Instruct: {config.RAG_QUERY_INSTRUCTION}\nQuery: {pergunta}"


def collection():
    global _collection
    if _collection is None:
        import chromadb
        from chromadb.config import Settings

        cliente = chromadb.PersistentClient(
            path=str(config.RAG_DIR), settings=Settings(anonymized_telemetry=False)
        )
        # Sem embedding_function: os vetores vêm sempre do janas-server.
        _collection = cliente.get_or_create_collection(
            config.RAG_COLLECTION, embedding_function=None, metadata={"hnsw:space": "cosine"}
        )
    return _collection


def _sha256(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def indexed_sources() -> dict[str, int]:
    """Arquivo -> número de trechos no índice."""
    contagem: dict[str, int] = {}
    dados = collection().get(include=["metadatas"])
    for meta in dados["metadatas"] or []:
        contagem[meta["source"]] = contagem.get(meta["source"], 0) + 1
    return contagem


def remove_source(fonte: str) -> None:
    collection().delete(where={"source": fonte})


async def index_file(caminho: Path, forcar: bool = False) -> str:
    """Indexa um arquivo. Devolve 'novo', 'atualizado', 'igual', 'vazio' ou 'grande'."""
    fonte = str(caminho)
    if caminho.stat().st_size > config.RAG_MAX_FILE_MB * 1024 * 1024:
        return "grande"
    sha = _sha256(caminho)
    existente = await asyncio.to_thread(
        collection().get, where={"source": fonte}, limit=1, include=["metadatas"]
    )
    if (existente["metadatas"] and not forcar
            and existente["metadatas"][0].get("sha") == sha
            and existente["metadatas"][0].get("v") == INDEX_VERSION):
        return "igual"

    trechos = await asyncio.to_thread(extract_chunks, caminho)
    if existente["metadatas"]:
        await asyncio.to_thread(remove_source, fonte)
    if not trechos:
        return "vazio"
    # O nome do arquivo entra no texto do embedding: ajuda a achar "o contrato
    # da empresa X" mesmo quando o trecho não repete o nome.
    vetores = await embed([
        f"Arquivo: {caminho.name}" + (f" ({t.where})" if t.where else "") + f"\n{t.text}" for t in trechos
    ])
    await asyncio.to_thread(
        collection().add,
        ids=[f"{sha[:16]}-{hashlib.sha1(fonte.encode()).hexdigest()[:8]}-{n}" for n in range(len(trechos))],
        embeddings=vetores,
        documents=[t.text for t in trechos],
        metadatas=[{"source": fonte, "name": caminho.name, "where": t.where, "sha": sha, "n": n,
                    "v": INDEX_VERSION}
                   for n, t in enumerate(trechos)],
    )
    return "atualizado" if existente["metadatas"] else "novo"


# --------------------------------------------------------------------------
# Busca (ferramenta do agente e do MCP)
# --------------------------------------------------------------------------

async def search(consulta: str, pergunta: str, emit: Emit) -> ResearchResult:
    resultado = ResearchResult(query=consulta, question=pergunta, kind="documentos")
    inicio = time.perf_counter()
    try:
        total = await asyncio.to_thread(lambda: collection().count())
        if not total:
            resultado.error = ("nenhum documento indexado. O usuário indexa com "
                               ".\\AgenteV2\\rag.ps1 indexar <arquivo ou pasta>")
            return resultado
        await emit({"type": "status", "text": "Buscando nos documentos indexados..."})
        vetor = (await embed([query_text(consulta)]))[0]
        achados = await asyncio.to_thread(
            collection().query,
            query_embeddings=[vetor],
            n_results=min(config.RAG_TOP_K, total),
            include=["documents", "metadatas", "distances"],
        )
    except Exception as exc:
        resultado.error = str(exc) or type(exc).__name__
        return resultado
    finally:
        resultado.timings["busca"] = round(time.perf_counter() - inicio, 2)

    janelas = await asyncio.to_thread(
        _expand, achados["metadatas"][0], achados["distances"][0], config.RAG_NEIGHBORS
    )
    if janelas:
        corte = max(config.RAG_MIN_SIMILARITY, janelas[0]["similarity"] - config.RAG_MAX_GAP)
        janelas = [janelas[0]] + [j for j in janelas[1:] if j["similarity"] >= corte]
    blocos, usados = [], 0
    for n, janela in enumerate(janelas, start=1):
        if blocos and usados + len(janela["text"]) > config.RAG_MAX_CONTEXT_CHARS:
            break
        usados += len(janela["text"])
        local = f", {janela['where']}" if janela["where"] else ""
        titulo = f"{janela['name']}{local}"
        resultado.sources.append({
            "n": n, "title": titulo, "url": janela["source"], "method": "documento",
            "similarity": round(janela["similarity"], 3),
        })
        blocos.append(f"[{n}] {titulo}\n{janela['text']}")
    resultado.summary = "\n\n".join(blocos)
    return resultado


def _join_overlap(a: str, b: str) -> str:
    """Junta dois trechos vizinhos sem repetir a sobreposição entre eles."""
    # Sem teto fixo: no código a sobreposição é de linhas e pode passar de 400 caracteres.
    for tamanho in range(min(len(a), len(b)), 20, -1):
        if a.endswith(b[:tamanho]):
            return a + b[tamanho:]
    return f"{a}\n{b}"


def _where_range(primeiro: str, ultimo: str) -> str:
    """'p. 3' + 'p. 5' -> 'p. 3-5'; 'linhas 1-60' + 'linhas 51-110' -> 'linhas 1-110'."""
    if not primeiro or not ultimo or primeiro == ultimo:
        return primeiro or ultimo
    for prefixo in ("p. ", "linhas "):
        if primeiro.startswith(prefixo) and ultimo.startswith(prefixo):
            inicio = re.match(r"\d+", primeiro[len(prefixo):])
            fim = re.search(r"(\d+)$", ultimo)
            if inicio and fim:
                return f"{prefixo}{inicio.group()}-{fim.group(1)}"
    return f"{primeiro} … {ultimo}"


def _expand(metas: list[dict], distancias: list[float], vizinhos: int) -> list[dict]:
    """
    Troca cada trecho encontrado por uma janela com os vizinhos do mesmo arquivo.
    Janelas do mesmo arquivo que se encostam viram uma só, com a nota da melhor.
    Ordem final: da mais parecida para a menos.
    """
    faixas: dict[str, list[list]] = {}
    for meta, distancia in zip(metas, distancias):
        n = int(meta.get("n", 0))
        faixas.setdefault(meta["source"], []).append(
            [n - vizinhos, n + vizinhos, 1 - distancia, meta["name"], meta.get("where", "")]
        )

    janelas = []
    for fonte, lista in faixas.items():
        lista.sort()
        unidas = [lista[0]]
        for lo, hi, nota, nome, onde in lista[1:]:
            ultima = unidas[-1]
            if lo <= ultima[1] + 1:
                ultima[1] = max(ultima[1], hi)
                if nota > ultima[2]:
                    ultima[2], ultima[4] = nota, onde
            else:
                unidas.append([lo, hi, nota, nome, onde])
        for lo, hi, nota, nome, onde_achado in unidas:
            dados = collection().get(
                where={"$and": [{"source": fonte}, {"n": {"$gte": max(lo, 0)}}, {"n": {"$lte": hi}}]},
                include=["documents", "metadatas"],
            )
            pares = sorted(zip(dados["metadatas"], dados["documents"]), key=lambda p: p[0]["n"])
            if not pares:
                continue
            texto = pares[0][1]
            for _, doc in pares[1:]:
                texto = _join_overlap(texto, doc)
            # Páginas e linhas: a faixa inteira (p. 3-5). Seções: a do trecho
            # que de fato bateu com a pergunta, não a lista das vizinhas.
            if onde_achado.startswith("seção: "):
                onde = onde_achado
            else:
                onde = _where_range(pares[0][0].get("where", ""), pares[-1][0].get("where", ""))
            janelas.append({"source": fonte, "name": nome, "similarity": nota, "text": texto, "where": onde})
    janelas.sort(key=lambda j: j["similarity"], reverse=True)
    return janelas


ANSWER_SYSTEM = (
    "Você responde perguntas sobre os documentos do usuário. Use só os trechos fornecidos; "
    "cite a fonte de cada informação como [n]. Se os trechos não responderem à pergunta, "
    "diga isso claramente, sem inventar. Responda no idioma da pergunta, de forma direta e completa."
)


async def answer(pergunta: str, emit: Emit, on_text: Callable[[str], None]) -> ResearchResult:
    """Busca + resposta do modelo de chat (comando 'perguntar')."""
    from janas_client import reasoning_body

    r = await search(pergunta, pergunta, emit)
    if r.error and not r.summary:
        on_text(r.error)
        return r
    if not main_client.model:
        await main_client.discover_model()
    stream = await main_client.api.chat.completions.create(
        model=main_client.model,
        messages=[{"role": "system", "content": ANSWER_SYSTEM},
                  {"role": "user", "content": f"{r.to_tool_message()}\n\nPergunta: {pergunta}"}],
        temperature=config.TEMPERATURE,
        max_tokens=config.ANSWER_MAX_TOKENS,
        stream=True,
        extra_body=reasoning_body(False),
    )
    async for chunk in stream:
        if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
            on_text(chunk.choices[0].delta.content)
    return r


# --------------------------------------------------------------------------
# Linha de comando
# --------------------------------------------------------------------------

async def _cli_index(alvos: list[str], forcar: bool) -> None:
    contagem: dict[str, int] = {}
    inicio = time.perf_counter()
    for alvo in alvos:
        caminho = Path(alvo)
        if not caminho.exists():
            print(f"não encontrado: {alvo}")
            continue
        for arquivo in iter_files(caminho):
            try:
                estado = await index_file(arquivo, forcar)
            except Exception as exc:
                estado = "erro"
                print(f"  erro      {arquivo}: {exc}")
            else:
                print(f"  {estado:<9} {arquivo}")
            contagem[estado] = contagem.get(estado, 0) + 1
    resumo = ", ".join(f"{v} {k}" for k, v in sorted(contagem.items())) or "nenhum arquivo suportado"
    print(f"\n{resumo}. {time.perf_counter() - inicio:.1f} s. Trechos no índice: {collection().count()}.")


async def _cli_search(pergunta: str) -> None:
    async def emit(_evento: dict) -> None:
        return None

    r = await search(pergunta, pergunta, emit)
    if r.error and not r.summary:
        print(r.error)
        return
    print(r.summary)
    _print_sources(r)


def _print_sources(r: ResearchResult) -> None:
    print("\nFontes:")
    for s in r.sources:
        print(f"  [{s['n']}] {s['title']} (similaridade {s['similarity']:.2f})")


async def _cli_answer(pergunta: str) -> None:
    async def emit(_evento: dict) -> None:
        return None

    r = await answer(pergunta, emit, lambda t: print(t, end="", flush=True))
    print()
    if r.sources:
        _print_sources(r)


def _cli_remove(alvos: list[str]) -> None:
    fontes = indexed_sources()
    for alvo in alvos:
        base = str(Path(alvo).resolve())
        apagar = [f for f in fontes if f == base or f.startswith(base.rstrip("\\/") + "\\")]
        for fonte in apagar:
            remove_source(fonte)
            print(f"  removido  {fonte}")
        if not apagar:
            print(f"nada indexado em {base}")


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if not argv or argv[0] not in ("indexar", "buscar", "perguntar", "listar", "remover"):
        print(__doc__)
        return 2
    # Aspas soltas no fim vêm de "D:\pasta\" digitado no PowerShell.
    comando, resto = argv[0], [a.strip().strip('"') for a in argv[1:]]
    if comando == "indexar":
        forcar = any(a.lower() in ("--forcar", "-forcar") for a in resto)
        alvos = [a for a in resto if a.lower() not in ("--forcar", "-forcar")]
        if not alvos:
            print("indique um arquivo ou pasta")
            return 2
        asyncio.run(_cli_index(alvos, forcar))
    elif comando == "buscar":
        asyncio.run(_cli_search(" ".join(resto)))
    elif comando == "perguntar":
        asyncio.run(_cli_answer(" ".join(resto)))
    elif comando == "listar":
        fontes = indexed_sources()
        for fonte, n in sorted(fontes.items()):
            print(f"{n:>6}  {fonte}")
        print(f"\n{len(fontes)} arquivos, {sum(fontes.values())} trechos.")
    else:
        _cli_remove(resto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
