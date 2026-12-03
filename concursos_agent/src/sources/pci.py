"""
PCI Concursos: a listagem de concursos abertos e as páginas de notícia.

robots.txt do PCI (conferido em 01/12/2026): /concursos/ e /noticias/ são
permitidos; PDFs (/*.pdf, /pdf/) e .php são proibidos. Por isso o texto do
edital vem da página de notícia, e nada de PDF é baixado daqui.
Se o site recusar (403/429), net.Bloqueado sobe: não contornar.

Também existe o MCP oficial (https://mcp.pciconcursos.com.br/mcp), mas ele
devolve no máximo 30 concursos por consulta; a listagem traz todos de uma vez.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import date

from bs4 import BeautifulSoup

from . import Anuncio

LISTAGEM_URL = "https://www.pciconcursos.com.br/concursos/"
_DATA = re.compile(r"(\d{1,2})(?:/(\d{1,2}))?(?:/(\d{4}))?")


def _valor_reais(texto: str) -> float | None:
    m = re.search(r"R\$\s*([\d.]+,\d{2})", texto)
    return float(m.group(1).replace(".", "").replace(",", ".")) if m else None


def parse_periodo(texto: str) -> tuple[date | None, date | None, str]:
    """
    Coluna "Inscrição até" da listagem. Formatos vistos:
      14/12/2026 | 12/11/2026 a 14/12/2026 | 12 a 14/12/2026 | 12/11 a 14/12/2026
      Prorrogado até 14/12/2026 | Reaberto até ... | Reabertura de A a B
      Prorrogado de A a B | Suspenso
    Devolve (início, fim, situação).
    """
    t = " ".join(texto.split()).lower()
    if "suspens" in t:
        return None, None, "suspenso"
    situacao = "prorrogado" if "prorrog" in t else "reaberto" if "reab" in t else "aberto"
    partes = [m for m in _DATA.finditer(t) if m.group(0)]
    if not partes:
        return None, None, situacao
    ult = partes[-1]
    if not (ult.group(2) and ult.group(3)):
        return None, None, situacao
    fim = date(int(ult.group(3)), int(ult.group(2)), int(ult.group(1)))
    inicio = None
    if len(partes) >= 2 and " a " in f" {t} ":
        p = partes[-2]
        dia = int(p.group(1))
        mes = int(p.group(2)) if p.group(2) else fim.month
        ano = int(p.group(3)) if p.group(3) else fim.year
        if not p.group(3) and (mes, dia) > (fim.month, fim.day):
            ano -= 1  # "20/12 a 10/01/2027": o início é do ano anterior
        try:
            inicio = date(ano, mes, dia)
        except ValueError:
            inicio = None
    return inicio, fim, situacao


def parse_listagem(pagina: str) -> list[Anuncio]:
    sopa = BeautifulSoup(pagina, "html.parser")
    anuncios: list[Anuncio] = []
    vistos: set[str] = set()
    for ca in sopa.find_all("div", class_="ca"):
        link = ca.find("a", href=True)
        if not link or "/noticias/" not in link["href"]:
            continue
        url = link["href"]
        if url in vistos:
            continue
        vistos.add(url)
        grupo = ca.find_previous("div", class_="ua")
        cc = ca.find_next("div", class_="cc")
        cd = ca.find_next("div", class_="cd")
        ce = ca.find_next("div", class_="ce")
        uf = (cc.get_text(strip=True) if cc else "").replace("\xa0", "").strip().upper()
        if not re.fullmatch(r"[A-Z]{2}", uf):
            uf = "BR" if grupo is None or grupo.get("id", "").upper() == "NACIONAL" else grupo.get("id", "").upper()
        linhas_cd = [x.strip() for x in cd.get_text("\n").split("\n") if x.strip()] if cd else []
        vagas_sal = linhas_cd[0] if linhas_cd else ""
        m_vagas = re.match(r"(\d[\d.]*)\s+vagas?", vagas_sal)
        inicio, fim, situacao = parse_periodo(ce.get_text(" ") if ce else "")
        anuncios.append(Anuncio(
            fonte="pci",
            url=url,
            orgao=html_lib.unescape(link.get_text(strip=True)),
            uf=uf,
            titulo=html_lib.unescape(link.get("title", "")),
            vagas=int(m_vagas.group(1).replace(".", "")) if m_vagas else None,
            salario_max=_valor_reais(vagas_sal),
            cargos_resumo=linhas_cd[1] if len(linhas_cd) > 1 else "",
            niveis=[n.strip() for n in (linhas_cd[2] if len(linhas_cd) > 2 else "").split("/") if n.strip()],
            prazo_inicio=inicio,
            prazo_fim=fim,
            situacao=situacao,
        ))
    return anuncios


def texto_noticia(pagina: str) -> str:
    """O corpo da notícia, sem menu, anúncios nem a venda de apostilas."""
    sopa = BeautifulSoup(pagina, "html.parser")
    for lixo in sopa(["script", "style", "noscript", "iframe", "form"]):
        lixo.decompose()
    bloco = sopa.find(id="noticia") or sopa.find(id="noticias") or sopa.body or sopa
    texto = " ".join(bloco.get_text(" ").split())
    # Começa no título (h1) se houver; termina antes da propaganda.
    h1 = sopa.find("h1")
    if h1:
        titulo = " ".join(h1.get_text(" ").split())
        i = texto.find(titulo)
        if i >= 0:
            texto = texto[i:]
    for fim in ("Maximize seu potencial", "Compartilhe:", "Garanta sua preparação", "Confira também o podcast"):
        j = texto.find(fim)
        if j > 0:
            texto = texto[:j]
    return texto.strip()


NOME = "pci"


def buscar(http) -> list[Anuncio]:
    return parse_listagem(http.get_text(LISTAGEM_URL))


def texto(http, anuncio: Anuncio) -> str:
    return texto_noticia(http.get_text(anuncio.url))
