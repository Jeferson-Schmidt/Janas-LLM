"""
Hugging Face Daily Papers (https://huggingface.co/api/daily_papers): artigos
destacados pela comunidade, com votos. Os votos viram sinal de relevância e o
artigo se junta ao mesmo do arXiv pelo id.
"""

from __future__ import annotations

import json

from . import Item, data_de

NOME, TIPO = "hf_papers", "artigo"
URL = "https://huggingface.co/api/daily_papers?limit=100"


def parse(conteudo: bytes) -> list[Item]:
    itens = []
    for entrada in json.loads(conteudo):
        p = entrada.get("paper") or {}
        pid = str(p.get("id") or "").strip()
        titulo = (p.get("title") or entrada.get("title") or "").strip()
        if not pid or not titulo:
            continue
        autores = ", ".join(a.get("name", "") for a in (p.get("authors") or [])[:8] if isinstance(a, dict))
        try:
            votos = int(p.get("upvotes") or 0)
        except (TypeError, ValueError):
            votos = 0
        itens.append(Item(fonte=NOME, tipo=TIPO, titulo=" ".join(titulo.split()),
                          url=f"https://arxiv.org/abs/{pid}", resumo=(p.get("summary") or entrada.get("summary") or "")[:4000],
                          autores=autores, data=data_de(p.get("publishedAt") or entrada.get("publishedAt")),
                          arxiv_id=pid, sinais={"votos_hf": votos}))
    return itens


def buscar(http, cfg: dict) -> list[Item]:
    return parse(http.get_bytes(URL))
