"""
arXiv: RSS diário oficial (https://rss.arxiv.org/rss/<categoria>).

A API (export.arxiv.org) tem "Disallow: /" no robots.txt (conferido em
03/12/2026); o RSS não tem robots.txt e traz título, autores, categorias e o
abstract completo dos anúncios do dia.
"""

from __future__ import annotations

import re

from . import Item, ler_feed

NOME, TIPO = "arxiv", "artigo"
URL = "https://rss.arxiv.org/rss/{cat}"


def limpar(item: Item) -> Item | None:
    """'arXiv:2612.02466v1 Announce Type: new  Abstract: ...' -> só o abstract. Substituições (replace) ficam de fora."""
    tipo = re.search(r"Announce Type:\s*([a-z\-]+)", item.resumo)
    if tipo and tipo.group(1).startswith("replace"):
        return None  # versão nova de artigo antigo: não é novidade
    item.resumo = re.sub(r"^.*?Abstract:\s*", "", item.resumo, flags=re.DOTALL).strip()
    return item


def parse(conteudo: bytes) -> list[Item]:
    itens = []
    for it in ler_feed(conteudo, NOME, TIPO):
        it = limpar(it)
        if it and it.arxiv_id:
            it.url = f"https://arxiv.org/abs/{it.arxiv_id}"
            itens.append(it)
    return itens


def buscar(http, cfg: dict) -> list[Item]:
    por_id: dict[str, Item] = {}
    for cat in cfg["arxiv_categorias"]:
        for it in parse(http.get_bytes(URL.format(cat=cat))):
            atual = por_id.get(it.arxiv_id)
            if atual is None:
                por_id[it.arxiv_id] = it
            else:
                atual.categorias = sorted(set(atual.categorias) | set(it.categorias))
    return list(por_id.values())
