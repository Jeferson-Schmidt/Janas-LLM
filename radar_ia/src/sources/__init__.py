"""
Fontes do Radar de IA. Cada módulo tem:
  NOME, TIPO                    identificador e tipo ("artigo", "publicado", "laboratorio", "noticia")
  buscar(http, cfg) -> [Item]   itens recentes (uma lista por execução)

Todas usam APIs ou feeds oficiais (RSS/JSON); Anthropic e Meta AI, que não
têm RSS, pela página de notícias (robots.txt permite; conferido por net.Http).
"""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET


@dataclass
class Item:
    fonte: str                     # "arxiv", "hf_papers", "openalex", nome do blog/jornal...
    tipo: str                      # "artigo" | "publicado" | "laboratorio" | "noticia"
    titulo: str
    url: str
    resumo: str = ""               # abstract / descrição do feed
    autores: str = ""
    data: datetime | None = None
    categorias: list[str] = field(default_factory=list)
    arxiv_id: str = ""
    doi: str = ""
    sinais: dict = field(default_factory=dict)   # ex.: {"votos_hf": 12, "veiculo": "Nature"}
    sem_data: bool = False         # página sem data (Anthropic/Meta): primeira vez = linha de base

    @property
    def chave(self) -> str:
        """Identidade para não repetir: arXiv > DOI > título normalizado."""
        if self.arxiv_id:
            return f"arxiv:{self.arxiv_id}"
        if self.doi:
            return f"doi:{self.doi.lower()}"
        return "t:" + hashlib.sha256(normalizar(self.titulo).encode()).hexdigest()[:24]


def normalizar(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto or "").lower()
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def sem_tags(texto: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", texto or "")).split())


def arxiv_id_de(texto: str) -> str:
    m = re.search(r"(?:arxiv\.org/(?:abs|pdf)/|arXiv:)(\d{4}\.\d{4,5})", texto or "", re.IGNORECASE)
    return m.group(1) if m else ""


def data_de(texto: str | None) -> datetime | None:
    if not texto:
        return None
    texto = texto.strip()
    try:
        d = parsedate_to_datetime(texto)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(texto.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _primeiro(filhos: dict, *nomes: str):
    """Primeiro elemento presente. (Não usar 'or': um Element sem filhos é falso mesmo com texto.)"""
    for nome in nomes:
        el = filhos.get(nome)
        if el is not None:
            return el
    return None


def ler_feed(conteudo: bytes, fonte: str, tipo: str) -> list[Item]:
    """RSS 2.0 ou Atom genérico."""
    raiz = ET.fromstring(conteudo)
    itens: list[Item] = []
    ns_atom = "{http://www.w3.org/2005/Atom}"
    for el in raiz.iter():
        nome = el.tag.rsplit("}", 1)[-1]
        if nome not in ("item", "entry"):
            continue
        filhos: dict = {}
        for c in el:
            filhos.setdefault(c.tag.rsplit("}", 1)[-1], c)  # o primeiro de cada nome (há vários <link> no Atom)
        titulo = sem_tags((filhos.get("title").text if filhos.get("title") is not None else "") or "")
        link_el = filhos.get("link")
        url = ""
        if link_el is not None:
            url = (link_el.text or "").strip() or link_el.get("href", "")
        if not url:
            alt = next((c for c in el.findall(f"{ns_atom}link") if c.get("rel", "alternate") == "alternate"), None)
            url = alt.get("href", "") if alt is not None else ""
        desc_el = _primeiro(filhos, "description", "summary", "content", "encoded")
        resumo = sem_tags(desc_el.text if desc_el is not None and desc_el.text else "")
        data_el = _primeiro(filhos, "pubDate", "published", "updated", "date")
        autor = _primeiro(filhos, "creator", "author")
        autores = ""
        if autor is not None:
            autores = (autor.text or "").strip() or " ".join(x.text or "" for x in autor).strip()
        categorias = [(c.text or c.get("term", "")).strip() for c in el if c.tag.rsplit("}", 1)[-1] == "category"]
        if titulo and url:
            itens.append(Item(fonte=fonte, tipo=tipo, titulo=titulo, url=url.strip(), resumo=resumo[:4000],
                              autores=autores[:300], data=data_de(data_el.text if data_el is not None else None),
                              categorias=[c for c in categorias if c], arxiv_id=arxiv_id_de(url)))
    return itens
