"""
OpenAlex (https://api.openalex.org): artigos já publicados em revistas e
conferências, na subárea oficial "Artificial Intelligence" (subfield 1702).

A subárea traz ~1.800 trabalhos por semana de qualidade muito variada, então
só ficam os de veículos da lista `veiculos_confiaveis` (config.yaml):
  "=Nome"        nome exato
  "Palavra"      (uma palavra) nome que começa com ela: "Nature" pega "Nature Communications"
  "Várias palavras"  trecho do nome
"""

from __future__ import annotations

import json
from datetime import date, timedelta

from . import Item, data_de

NOME, TIPO = "openalex", "publicado"
DIAS = 7
PAGINAS = 5  # ~1.000 dos ~1.800 trabalhos da semana; os de veículos confiáveis são poucos
URL = ("https://api.openalex.org/works?filter=primary_topic.subfield.id:1702,from_publication_date:{desde},"
       "primary_location.source.type:journal|conference&sort=publication_date:desc&per-page=200&page={pagina}"
       "&select=id,doi,title,publication_date,primary_location,authorships,abstract_inverted_index,cited_by_count")


def confiavel(veiculo: str, lista: list[str]) -> bool:
    v = (veiculo or "").lower().strip()
    if not v:
        return False
    for termo in lista:
        t = termo.lower().strip()
        if t.startswith("="):
            if v == t[1:].strip():
                return True
        elif " " not in t:
            if v == t or v.startswith(t + " "):
                return True
        elif t in v:
            return True
    return False


def abstract(indice: dict | None) -> str:
    """O OpenAlex guarda o abstract como índice invertido {palavra: [posições]}."""
    if not indice:
        return ""
    posicoes = [(p, palavra) for palavra, lista in indice.items() for p in lista]
    return " ".join(palavra for _, palavra in sorted(posicoes))


def parse(conteudo: bytes, veiculos: list[str]) -> list[Item]:
    itens = []
    for w in json.loads(conteudo).get("results", []):
        fonte = ((w.get("primary_location") or {}).get("source") or {})
        veiculo = fonte.get("display_name") or ""
        if not confiavel(veiculo, veiculos) or not w.get("title"):
            continue
        doi = (w.get("doi") or "").replace("https://doi.org/", "")
        url = w.get("doi") or (w.get("primary_location") or {}).get("landing_page_url") or w.get("id")
        autores = ", ".join(((a.get("author") or {}).get("display_name") or "") for a in (w.get("authorships") or [])[:8])
        itens.append(Item(fonte=NOME, tipo=TIPO, titulo=" ".join(w["title"].split()), url=url,
                          resumo=abstract(w.get("abstract_inverted_index"))[:4000], autores=autores,
                          data=data_de(w.get("publication_date")), doi=doi,
                          sinais={"veiculo": veiculo, "citacoes": w.get("cited_by_count") or 0}))
    return itens


def buscar(http, cfg: dict) -> list[Item]:
    desde = (date.today() - timedelta(days=DIAS)).isoformat()
    # Paginação por número (page=N): a por cursor respondeu 401 sem chave de API
    # em 03/12/2026, e não se contorna.
    itens = []
    for pagina in range(1, PAGINAS + 1):
        conteudo = http.get_bytes(URL.format(desde=desde, pagina=pagina))
        dados = json.loads(conteudo)
        itens += parse(conteudo, cfg["veiculos_confiaveis"])
        if len(dados.get("results", [])) < 200:
            break
    return itens
