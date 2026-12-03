"""
PDF de edital -> só as partes que interessam ao modelo.

Um edital tem 30-80 páginas (100 mil+ caracteres). O modelo precisa só de
cargos, vagas, remuneração e período de inscrição: o texto é quebrado em
blocos, cada bloco ganha nota pelas palavras-chave, e os melhores voltam na
ordem original até o limite (~12 mil caracteres, ~3-4 mil tokens).
"""

from __future__ import annotations

import io
import logging
import re

# PDFs de banca costumam ter a tabela de objetos torta; o pypdf conserta e
# avisa centenas de vezes. Só os erros interessam.
logging.getLogger("pypdf").setLevel(logging.ERROR)

PALAVRAS = {
    "inscriç": 4, "inscrições": 4, "período de inscri": 6, "prazo": 2,
    "remuneraç": 5, "vencimento": 4, "salário": 4, "subsídio": 3, "r$": 2,
    "cargo": 2, "vaga": 3, "cadastro reserva": 3, "cadastro de reserva": 3,
    "escolaridade": 3, "requisito": 2, "carga horária": 2, "edital n": 3, "abertura": 2,
}
BLOCO = 900


def texto_pdf(dados: bytes, max_paginas: int = 120) -> str:
    from pypdf import PdfReader

    leitor = PdfReader(io.BytesIO(dados))
    partes = []
    for pagina in leitor.pages[:max_paginas]:
        try:
            partes.append(pagina.extract_text() or "")
        except Exception:
            continue  # página com fonte quebrada: segue com as outras
    return "\n".join(partes)


def cortar(texto: str, limite: int = 12000) -> str:
    texto = re.sub(r"[ \t]+", " ", texto)
    if len(texto) <= limite:
        return texto.strip()
    blocos = [texto[i:i + BLOCO] for i in range(0, len(texto), BLOCO)]
    notas = []
    for n, b in enumerate(blocos):
        baixo = b.lower()
        nota = sum(peso * baixo.count(p) for p, peso in PALAVRAS.items())
        nota += 3 if n == 0 else 0  # o início traz órgão e número do edital
        notas.append(nota)
    escolhidos, total = set(), 0
    for n in sorted(range(len(blocos)), key=lambda i: -notas[i]):
        if total + len(blocos[n]) > limite:
            break
        escolhidos.add(n)
        total += len(blocos[n])
    return "\n[...]\n".join(blocos[n].strip() for n in sorted(escolhidos))
