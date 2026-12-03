"""
Chave de deduplicação.

Diferença do plano original (CLAUDE.md seção 5): a banca fica FORA da chave.
O nome dela vem do modelo e varia ("Instituto Avalia" x "Avalia"), o que
criaria duplicatas; o órgão vem da listagem (estável) e a UF separa
prefeituras de mesmo nome em estados diferentes.

Entre fontes diferentes (PCI x banca x DOU) a chave pode não bater por causa
do nome do órgão; aí o pipeline procura um edital da mesma UF, ano e número
com órgão parecido (parecidos()) e usa a chave dele.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata


def sem_acentos(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in texto if not unicodedata.combining(c))


def normalizar(texto: str) -> str:
    t = sem_acentos(texto).lower()
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


_UF_FIM = r"\s+(ac|al|ap|am|ba|ce|df|es|go|ma|mt|ms|mg|pa|pb|pr|pe|pi|rj|rn|rs|ro|rr|sc|sp|se|to)$"
# Fontes diferentes chamam a mesma prefeitura de jeitos diferentes:
# "Prefeitura de Concórdia" (PCI), "Município de Concórdia" (banca),
# "Prefeitura Municipal de Concórdia", "PM Concórdia" (FEPESE).
# Câmara, fundação, autarquia etc. continuam separados.
_MUNICIPIO = re.compile(r"^(prefeitura municipal|prefeitura do municipio|prefeitura|municipio|pm)( de| do| da)?\s+")


def normalizar_orgao(orgao: str) -> str:
    t = normalizar(orgao)
    # Sufixo de UF ("prefeitura de x sc", "trt 4 rs") sai: a UF já está na chave.
    t = re.sub(_UF_FIM, "", t)
    t = _MUNICIPIO.sub("municipio ", t)
    return t


_VAZIAS = {"de", "do", "da", "dos", "das", "e", "municipio", "estado", "secretaria", "municipal", "publico"}


def parecidos(a: str, b: str) -> bool:
    """Mesmo órgão escrito de outro jeito? (palavras em comum, sem as genéricas)."""
    pa = set(normalizar_orgao(a).split()) - _VAZIAS
    pb = set(normalizar_orgao(b).split()) - _VAZIAS
    if not pa or not pb:
        return False
    comum = len(pa & pb)
    return comum / min(len(pa), len(pb)) >= 0.75


def normalizar_numero(numero: str | None) -> str:
    """'Edital nº 01/2026' -> '1/2026'."""
    if not numero:
        return ""
    partes = re.findall(r"\d+", numero)
    return "/".join(str(int(p)) for p in partes)


def chave(orgao: str, uf: str, ano: int | None, numero: str | None, cargos: list[dict]) -> str:
    base = [normalizar_orgao(orgao), (uf or "").upper(), str(ano or "")]
    num = normalizar_numero(numero)
    if num:
        base.append(f"n:{num}")
    else:
        principais = sorted({normalizar(c.get("nome", "")) for c in cargos if c.get("nome")})[:3]
        base.append("c:" + "|".join(principais))
    return hashlib.sha256("#".join(base).encode()).hexdigest()[:32]
