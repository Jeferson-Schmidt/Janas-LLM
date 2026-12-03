"""Reúne as fontes (cada uma isolada) e junta o mesmo artigo vindo de lugares diferentes."""

from __future__ import annotations

from typing import Callable

from .net import Bloqueado, Proibido
from .sources import Item, arxiv, hf_papers, laboratorios, noticias, openalex

FONTES = {m.NOME: m for m in (arxiv, hf_papers, openalex, laboratorios, noticias)}


class NenhumaFonte(Exception):
    pass


def juntar(itens: list[Item]) -> list[Item]:
    """
    Um item por chave (arXiv id > DOI > título). O HF Daily Papers traz o
    mesmo artigo do arXiv: os votos passam para o item do arXiv. Os sinais de
    todas as cópias são somados ao item que fica.
    """
    por_chave: dict[str, Item] = {}
    for it in itens:
        atual = por_chave.get(it.chave)
        if atual is None:
            por_chave[it.chave] = it
            continue
        for k, v in it.sinais.items():
            atual.sinais.setdefault(k, v)
        if len(it.resumo) > len(atual.resumo):
            atual.resumo = it.resumo
        atual.categorias = sorted(set(atual.categorias) | set(it.categorias))
        if it.fonte == "arxiv" and atual.fonte == "hf_papers":
            atual.fonte = "arxiv"  # o artigo é do arXiv; o HF é sinal
    return list(por_chave.values())


def coletar(http, cfg: dict, log: Callable[[str], None]) -> list[Item]:
    itens: list[Item] = []
    ok = 0
    for nome in cfg["fontes"]:
        fonte = FONTES[nome]
        try:
            lista = fonte.buscar(http, cfg)
        except Proibido as exc:
            log(f"fonte {nome}: {exc}; não acessada")
            continue
        except Bloqueado as exc:
            log(f"fonte {nome} recusou ({exc}); não insistir, tenta amanhã")
            continue
        except Exception as exc:
            log(f"fonte {nome} falhou: {type(exc).__name__}: {exc}")
            continue
        ok += 1
        erros = getattr(fonte.buscar, "erros", [])
        log(f"fonte {nome}: {len(lista)} item(ns)" + (f" (com erro: {', '.join(erros)})" if erros else ""))
        itens += lista
    if not ok:
        raise NenhumaFonte("nenhuma fonte respondeu")
    return juntar(itens)
