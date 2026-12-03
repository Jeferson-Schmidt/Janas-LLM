"""
Pré-nota, SEM o modelo de chat: decide quais poucos itens o modelo lê.

Só o arXiv anuncia centenas de artigos por dia; o 35B leva ~10 s por item.
A pré-nota (0 a 1) combina:
  - afinidade com os temas: embeddings (Qwen3-Embedding no janas-server, se
    carregado com -Embeddings) entre o item e a descrição de cada tema;
    sem embeddings, só as palavras-chave;
  - palavras-chave dos temas no título e no resumo;
  - sinais externos: votos no Hugging Face (comunidade) e veículo confiável.
Os de maior pré-nota de cada tipo seguem para o modelo (cotas no config).
"""

from __future__ import annotations

import math
import re

from .llm import cosseno
from .sources import Item, normalizar


def palavras_chave(temas: dict[str, str]) -> dict[str, list[str]]:
    """'... palavras: llm, agent, tool use' -> ['llm', 'agent', 'tool use'] por tema."""
    saida = {}
    for nome, descricao in temas.items():
        m = re.search(r"palavras?\s*:\s*(.*)$", descricao, flags=re.IGNORECASE | re.DOTALL)
        trecho = m.group(1) if m else descricao
        saida[nome] = [normalizar(p) for p in trecho.split(",") if len(normalizar(p)) > 2]
    return saida


def acertos(item: Item, chaves: list[str]) -> int:
    texto = f" {normalizar(item.titulo)} {normalizar(item.titulo)} {normalizar(item.resumo[:1500])} "
    return sum(1 for c in chaves if f" {c} " in texto or (len(c) > 6 and c in texto))


def texto_para_embedding(item: Item) -> str:
    return f"{item.titulo}\n{item.resumo[:700]}"


def pre_notas(itens: list[Item], temas: dict[str, str], llm=None, log=print) -> None:
    """Grava em item.sinais: 'pre_nota', 'tema_provavel', 'afinidade'."""
    chaves = palavras_chave(temas)
    afinidades: list[dict[str, float]] = [{} for _ in itens]
    if llm is not None and getattr(llm, "tem_embeddings", False) and itens and temas:
        try:
            vt = llm.embed([f"Instruct: Given a research interest, retrieve related AI papers and news\nQuery: {nome}: {d}"
                            for nome, d in temas.items()])
            vi = llm.embed([texto_para_embedding(i) for i in itens])
            for k, v in enumerate(vi):
                afinidades[k] = {nome: cosseno(v, t) for nome, t in zip(temas, vt)}
        except Exception as exc:
            log(f"embeddings indisponíveis ({type(exc).__name__}); usando só palavras-chave")
            afinidades = [{} for _ in itens]
    for item, afin in zip(itens, afinidades):
        por_tema = {nome: acertos(item, ch) for nome, ch in chaves.items()}
        tema_kw = max(por_tema, key=por_tema.get) if por_tema else ""
        # 5 acertos para a nota cheia: com 3, metade do arXiv do dia chegava a 1,0 (teste de 03/12).
        kw = min(1.0, (por_tema.get(tema_kw, 0)) / 5)
        if afin:
            tema = max(afin, key=afin.get)
            # Similaridade de cosseno útil fica entre ~0,2 (nada a ver) e ~0,6 (muito próximo).
            emb = max(0.0, min(1.0, (afin[tema] - 0.2) / 0.4))
            base = 0.65 * emb + 0.35 * kw
        else:
            tema, base = tema_kw, kw
        votos = item.sinais.get("votos_hf", 0) or 0
        bonus = min(0.3, math.log1p(votos) / 15) if votos else 0.0
        if item.sinais.get("veiculo"):
            bonus += 0.1
        if item.tipo in ("laboratorio", "noticia"):
            bonus += 0.05  # poucos por dia e já curados por quem publica
        item.sinais["pre_nota"] = round(min(1.0, base + bonus), 4)
        item.sinais["tema_provavel"] = tema if (afin or por_tema.get(tema_kw)) else ""
        if afin:
            item.sinais["afinidade"] = round(afin[tema], 4)


def escolher(itens: list[Item], cotas: dict[str, int]) -> list[Item]:
    """Os de maior pré-nota de cada tipo, até a cota do tipo."""
    escolhidos = []
    for tipo, cota in cotas.items():
        do_tipo = sorted((i for i in itens if i.tipo == tipo), key=lambda i: -i.sinais.get("pre_nota", 0))
        escolhidos += do_tipo[:cota]
    return escolhidos
