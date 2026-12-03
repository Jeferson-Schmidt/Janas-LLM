"""
Blogs oficiais dos laboratórios de IA.

Com RSS: OpenAI, Google DeepMind, Google Research, Microsoft Research,
Hugging Face e BAIR (Berkeley). Sem RSS: Anthropic (/news) e Meta AI (/blog),
lidos pela página (robots.txt permite; conferido em 03/12/2026 e a cada
execução pelo net.Http). Essas duas não trazem data: na primeira execução os
posts existentes viram linha de base (não são enviados).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from . import Item, ler_feed

NOME, TIPO = "laboratorios", "laboratorio"
DIAS = 4

FEEDS = {
    "OpenAI": "https://openai.com/news/rss.xml",
    "Google DeepMind": "https://deepmind.google/blog/rss.xml",
    "Google Research": "https://research.google/blog/rss/",
    "Microsoft Research": "https://www.microsoft.com/en-us/research/feed/",
    "Hugging Face": "https://huggingface.co/blog/feed.xml",
    "BAIR (Berkeley)": "https://bair.berkeley.edu/blog/feed.xml",
}
ANTHROPIC = "https://www.anthropic.com/news"
META = "https://ai.meta.com/blog/"
_CATEGORIAS_ANTHROPIC = {"announcements", "features", "policy", "product", "research", "societal-impacts", "economic-futures"}
MAX_PAGINAS_META = 8


def recentes(itens: list[Item], dias: int = DIAS) -> list[Item]:
    corte = datetime.now(timezone.utc) - timedelta(days=dias)
    return [i for i in itens if i.data is None or i.data >= corte]


def parse_anthropic(pagina: str) -> list[Item]:
    sopa = BeautifulSoup(pagina, "html.parser")
    itens, vistos = [], set()
    for a in sopa.find_all("a", href=True):
        m = re.fullmatch(r"(?:https://www\.anthropic\.com)?/news/([a-z0-9-]+)", a["href"])
        if not m or m.group(1) in _CATEGORIAS_ANTHROPIC or m.group(1) in vistos:
            continue
        texto = " ".join(a.get_text(" ").split())
        if len(texto) < 15:
            continue  # ícones, "Read more"
        vistos.add(m.group(1))
        itens.append(Item(fonte="Anthropic", tipo=TIPO, titulo=texto[:200], url=f"https://www.anthropic.com/news/{m.group(1)}",
                          resumo=texto[:1500], sem_data=True))
    return itens


def links_meta(pagina: str) -> list[str]:
    sopa = BeautifulSoup(pagina, "html.parser")
    urls = []
    for a in sopa.find_all("a", href=True):
        url = urljoin(META, a["href"])
        if re.fullmatch(r"https://ai\.meta\.com/blog/[a-z0-9-]+/?", url) and url.rstrip("/") != META.rstrip("/"):
            url = url.rstrip("/") + "/"
            if url not in urls:
                urls.append(url)
    return urls


def meta_da_pagina(pagina: str, url: str) -> Item:
    sopa = BeautifulSoup(pagina, "html.parser")

    def og(nome: str) -> str:
        el = sopa.find("meta", attrs={"property": f"og:{nome}"}) or sopa.find("meta", attrs={"name": nome})
        return (el.get("content") or "").strip() if el else ""

    titulo = og("title") or (sopa.title.get_text(strip=True) if sopa.title else url)
    return Item(fonte="Meta AI", tipo=TIPO, titulo=titulo[:200], url=url, resumo=og("description")[:1500], sem_data=True)


def buscar(http, cfg: dict) -> list[Item]:
    buscar.erros = []
    itens: list[Item] = []
    erros = buscar.erros
    for nome, url in FEEDS.items():
        try:
            itens += recentes(ler_feed(http.get_bytes(url), nome, TIPO))
        except Exception as exc:  # um blog fora não derruba os outros
            erros.append(f"{nome}: {type(exc).__name__}")
    try:
        itens += parse_anthropic(http.get_text(ANTHROPIC))
    except Exception as exc:
        erros.append(f"Anthropic: {type(exc).__name__}")
    try:
        for url in links_meta(http.get_text(META))[:MAX_PAGINAS_META]:
            itens.append(meta_da_pagina(http.get_text(url), url))
    except Exception as exc:
        erros.append(f"Meta AI: {type(exc).__name__}")
    return itens  # buscar.erros: lido pelo coletor para o log
