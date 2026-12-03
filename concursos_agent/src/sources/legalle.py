"""
Legalle Concursos (RS/SC): https://portal.editais.legalleconcursos.com.br

Sem robots.txt (404 = sem restrição; conferido em 01/12/2026 e a cada execução
pelo net.Http). A lista de inscrições abertas traz, por edital: tipo e número
("Processo Seletivo - 003/2026"), órgão e período com horário. A página do
edital traz cidade - UF e os cargos com remuneração.
"""

from __future__ import annotations

import re
from datetime import date

from bs4 import BeautifulSoup

from . import Anuncio

NOME = "legalle"
LISTA_URL = "https://portal.editais.legalleconcursos.com.br/edital/index/abertos"
_DATA_HORA = re.compile(r"(\d{2})/(\d{2})/(\d{4})\s*(?:às\s*)?(\d{2}:\d{2})?")


def _data(m) -> date | None:
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def parse_lista(pagina: str) -> list[Anuncio]:
    sopa = BeautifulSoup(pagina, "html.parser")
    anuncios, vistos = [], set()
    for link in sopa.find_all("a", href=re.compile(r"/edital/ver/\d+")):
        url = link["href"]
        if url in vistos:
            continue
        vistos.add(url)
        card = link.find_parent("div", class_="card") or link.parent
        ps = [" ".join(p.get_text(" ").split()) for p in card.find_all("p")]
        tipo_num = ps[0] if ps else ""
        orgao = ps[1] if len(ps) > 1 else ""
        periodo = " ".join(ps[2:])
        datas = list(_DATA_HORA.finditer(periodo))
        if not datas:
            # A página mistura editais em andamento ("Mais detalhes", sem
            # período): só os com período de inscrição estão abertos (01/12: 8 de 168).
            continue
        numero = re.search(r"(\d{1,4}/\d{4})", tipo_num)
        anuncios.append(Anuncio(
            fonte=NOME, url=url, orgao=orgao, uf="", titulo=f"{tipo_num} {orgao}".strip(),
            prazo_inicio=_data(datas[0]) if len(datas) >= 2 else None,
            prazo_fim=_data(datas[-1]) if datas else None,
            prazo_fim_hora=datas[-1].group(4) if datas else None,
            oficial=True, numero=numero.group(1) if numero else None,
        ))
    return anuncios


def texto_pagina(pagina: str) -> str:
    sopa = BeautifulSoup(pagina, "html.parser")
    for lixo in sopa(["script", "style", "noscript", "nav", "header", "footer"]):
        lixo.decompose()
    texto = " ".join(sopa.get_text(" ").split())
    i = texto.find("Detalhes do edital")
    return texto[i:] if i >= 0 else texto


def buscar(http) -> list[Anuncio]:
    return parse_lista(http.get_text(LISTA_URL))


def texto(http, anuncio: Anuncio) -> str:
    return texto_pagina(http.get_text(anuncio.url))
