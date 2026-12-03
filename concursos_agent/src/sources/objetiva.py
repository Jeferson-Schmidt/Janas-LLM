"""
Objetiva Concursos (RS): https://concursos.objetivas.com.br

robots.txt (01/12/2026): proíbe /admin/, /painel/ e /uploads/; a lista e as
páginas /informacoes/N/ são permitidas. A página do concurso traz período com
horário e cargos, mas o salário vem como "Vide Edital": nesse caso o PDF do
edital (outro domínio, robots.txt conferido pelo net.Http) entra cortado.
"""

from __future__ import annotations

import re
from datetime import date
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .. import pdf
from . import Anuncio, salario_do_texto

NOME = "objetiva"
BASE = "https://concursos.objetivas.com.br"
LISTA_URL = BASE + "/index/abertos/"
_PERIODO = re.compile(r"Inscri\w+\s+de\s+(\d{2})/(\d{2})/(\d{4})\s+a\s+(\d{2})/(\d{2})/(\d{4})", re.IGNORECASE)
_NOME = re.compile(r"^(?P<tipo>.*?)\s+(?P<cidade>[A-ZÀ-Ú][A-ZÀ-Ú' .\-]+)/(?P<uf>[A-Z]{2})\s*-\s*(?P<ente>[^-]+?)\s*-")


def parse_lista(pagina: str) -> list[Anuncio]:
    sopa = BeautifulSoup(pagina, "html.parser")
    anuncios, vistos = [], set()
    for link in sopa.find_all("a", href=re.compile(r"/informacoes/\d+/?")):
        url = urljoin(BASE, link["href"])
        if url in vistos:
            continue
        vistos.add(url)
        linha = link.find_parent("tr") or link.parent
        texto = " ".join(linha.get_text(" ").split())
        m = _NOME.search(texto)
        cidade = m.group("cidade").strip().title() if m else ""
        ente = m.group("ente").strip() if m else ""
        orgao = f"{ente} de {cidade}" if cidade and ente else texto[:80]
        p = _PERIODO.search(texto)
        numero = re.search(r"(\d{1,4}/\d{4})", texto)
        anuncios.append(Anuncio(
            fonte=NOME, url=url, orgao=orgao, uf=m.group("uf") if m else "", titulo=texto[:200],
            prazo_inicio=date(int(p.group(3)), int(p.group(2)), int(p.group(1))) if p else None,
            prazo_fim=date(int(p.group(6)), int(p.group(5)), int(p.group(4))) if p else None,
            oficial=True, numero=numero.group(1) if numero else None,
        ))
    return anuncios


def texto_pagina(pagina: str) -> tuple[str, list[tuple[str, str]]]:
    """(texto principal, [(link do PDF, descrição)])."""
    sopa = BeautifulSoup(pagina, "html.parser")
    pdfs = [(a["href"], " ".join(a.get_text(" ").split())) for a in sopa.find_all("a", href=True)
            if ".pdf" in a["href"].lower()]
    for lixo in sopa(["script", "style", "noscript", "nav", "header", "footer"]):
        lixo.decompose()
    texto = " ".join(sopa.get_text(" ").split())
    i = texto.find("CONCURSOS")
    return (texto[i:] if i >= 0 else texto), pdfs


def buscar(http) -> list[Anuncio]:
    return parse_lista(http.get_text(LISTA_URL))


def texto(http, anuncio: Anuncio) -> str:
    principal, pdfs = texto_pagina(http.get_text(anuncio.url))
    if salario_do_texto(principal) is None and pdfs:
        # Prefere o edital de abertura; senão o primeiro PDF.
        alvo = next((u for u, d in pdfs if re.search(r"abertura|edital", d, re.I)), pdfs[0][0])
        try:
            principal += "\n\nEdital (trechos):\n" + pdf.cortar(pdf.texto_pdf(http.get_bytes(urljoin(anuncio.url, alvo))))
        except Exception as exc:  # PDF proibido pelo robots.txt, grande demais ou ilegível
            principal += f"\n\n(PDF do edital não lido: {type(exc).__name__})"
    return principal
