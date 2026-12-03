"""
FEPESE (SC): https://fepese.org.br/concursos/

robots.txt (01/12/2026): só /wp-admin/ proibido; os subdomínios dos concursos
(ex.: 2026cpvargem.fepese.org.br) não têm robots.txt (sem restrição). Conferido
a cada execução pelo net.Http.

Cada concurso é um subdomínio. As páginas quase não têm texto (título e
"abertura das inscrições"): cargos, salários e prazos estão no PDF do edital
(?go=download&arquivo=...pdf) e o período no cronograma (?go=cronograma).
O nome do órgão vem do título ("2026 - PM VARGEM") e é provisório: vale o
que o modelo extrair do edital.
"""

from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .. import pdf
from . import Anuncio

NOME = "fepese"
LISTA_URL = "https://fepese.org.br/concursos/"
_SUB = re.compile(r"https?://(\d{4}[a-z0-9]+)\.fepese\.org\.br", re.IGNORECASE)


def parse_lista(pagina: str) -> list[Anuncio]:
    subs = sorted({m.group(1).lower() for m in _SUB.finditer(pagina)})
    return [Anuncio(fonte=NOME, url=f"https://{s}.fepese.org.br/", orgao=f"FEPESE {s}", uf="",
                    titulo=s, oficial=True, orgao_provisorio=True) for s in subs]


def _sopa(html: str) -> BeautifulSoup:
    sopa = BeautifulSoup(html, "html.parser")
    for lixo in sopa(["script", "style", "noscript"]):
        lixo.decompose()
    return sopa


def _texto(sopa: BeautifulSoup) -> str:
    return " ".join(sopa.get_text(" ").split())


def buscar(http) -> list[Anuncio]:
    return parse_lista(http.get_text(LISTA_URL))


def texto(http, anuncio: Anuncio) -> str:
    inicio = _sopa(http.get_text(anuncio.url))
    partes = [_texto(inicio)]
    links = {a.get_text(strip=True).lower(): urljoin(anuncio.url, a["href"])
             for a in inicio.find_all("a", href=True) if "?go=" in a["href"]}
    if "cronograma" in links:
        partes.append("Cronograma: " + _texto(_sopa(http.get_text(links["cronograma"]))))
    if "edital" in links:
        pagina_edital = _sopa(http.get_text(links["edital"]))
        downloads = [(" ".join(a.get_text(" ").split()), urljoin(anuncio.url, a["href"]))
                     for a in pagina_edital.find_all("a", href=True) if "go=download" in a["href"]]
        # O edital de abertura ("Edital 001/2026"), não as retificações.
        alvo = next((u for d, u in downloads if re.match(r"edital", d, re.I)), downloads[-1][1] if downloads else None)
        if alvo:
            try:
                partes.append("Edital (trechos):\n" + pdf.cortar(pdf.texto_pdf(http.get_bytes(alvo))))
            except Exception as exc:
                partes.append(f"(PDF do edital não lido: {type(exc).__name__})")
    return "\n\n".join(p for p in partes if p)
