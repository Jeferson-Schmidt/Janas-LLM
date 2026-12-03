"""Notícias de tecnologia sobre IA, pelos feeds RSS oficiais (robots.txt conferido em 03/12/2026)."""

from __future__ import annotations

from . import Item, ler_feed
from .laboratorios import recentes

NOME, TIPO = "noticias", "noticia"
DIAS = 2

FEEDS = {
    "MIT Technology Review": "https://www.technologyreview.com/topic/artificial-intelligence/feed",
    "Ars Technica": "https://arstechnica.com/ai/feed/",
    "The Verge": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml",
}


def buscar(http, cfg: dict) -> list[Item]:
    buscar.erros = []
    itens = []
    for nome, url in FEEDS.items():
        try:
            itens += recentes(ler_feed(http.get_bytes(url), nome, TIPO), DIAS)
        except Exception as exc:
            buscar.erros.append(f"{nome}: {type(exc).__name__}")
    return itens
