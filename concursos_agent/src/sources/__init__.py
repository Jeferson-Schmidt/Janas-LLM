"""
Fontes de editais. Cada fonte é um módulo com:
  NOME                      identificador ("pci", "legalle"...)
  buscar(http) -> [Anuncio] concursos abertos (uma lista por execução)
  texto(http, anuncio) -> str  texto para o modelo (página, PDF cortado...)

Uma fonte que falhar (site fora, robots.txt proibindo, 403) não derruba as
outras: o coletor registra e segue.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date


@dataclass
class Anuncio:
    fonte: str                       # "pci" | "legalle" | "objetiva" | "fepese" | "dou"
    url: str                         # página do edital (identifica a notícia já lida)
    orgao: str
    uf: str                          # sigla; "BR" = nacional; "" = ainda desconhecida
    titulo: str = ""
    vagas: int | None = None
    salario_max: float | None = None
    cargos_resumo: str = ""
    niveis: list[str] = field(default_factory=list)
    prazo_inicio: date | None = None
    prazo_fim: date | None = None
    prazo_fim_hora: str | None = None   # "18:00", quando a fonte informa
    situacao: str = "aberto"         # aberto | prorrogado | reaberto | suspenso
    oficial: bool = False            # banca ou diário oficial (link preferido ao do agregador)
    texto: str | None = None         # texto já pronto (DOU); None = buscar com texto()
    numero: str | None = None        # número do edital, quando a listagem informa
    orgao_provisorio: bool = False   # nome da listagem não é o órgão (FEPESE): vale o do modelo
    uf_inferida: bool = False        # UF deduzida do texto por regex (não da listagem): o modelo pode corrigir


UFS = ("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO").split()
ESTADOS = {
    "acre": "AC", "alagoas": "AL", "amapá": "AP", "amazonas": "AM", "bahia": "BA", "ceará": "CE",
    "distrito federal": "DF", "espírito santo": "ES", "goiás": "GO", "maranhão": "MA",
    "mato grosso do sul": "MS", "mato grosso": "MT", "minas gerais": "MG", "pará": "PA", "paraíba": "PB",
    "paraná": "PR", "pernambuco": "PE", "piauí": "PI", "rio de janeiro": "RJ",
    "rio grande do norte": "RN", "rio grande do sul": "RS", "rondônia": "RO", "roraima": "RR",
    "santa catarina": "SC", "são paulo": "SP", "sergipe": "SE", "tocantins": "TO",
}
_UF_SIGLA = re.compile(r"\b[A-ZÀ-Ú][\wÀ-ú'.]*(?:\s+(?:d[aeo]s?\s+)?[A-ZÀ-Ú][\wÀ-ú'.]*)*\s*[-/–]\s*(" + "|".join(UFS) + r")\b")
_VALOR = re.compile(r"(?:R\$|remunera\w*|vencimento\w*|sal[aá]rio\w*|subs[ií]dio)\s*(?:[:\-]?\s*)(?:R\$\s*)?"
                    r"(\d{1,3}(?:\.\d{3})*,\d{2})", re.IGNORECASE)


def uf_do_texto(*textos: str) -> str:
    """'Garopaba - SC', 'TIO HUGO/RS' ou o nome do estado por extenso. '' se não achar."""
    for texto in textos:
        if not texto:
            continue
        m = _UF_SIGLA.search(texto)
        if m:
            return m.group(1)
        baixo = texto.lower()
        for nome in sorted(ESTADOS, key=len, reverse=True):  # "mato grosso do sul" antes de "mato grosso"
            if re.search(rf"\b{nome}\b", baixo):
                return ESTADOS[nome]
    return ""


def salario_do_texto(texto: str) -> float | None:
    """Maior valor em reais ligado a remuneração/vencimento/salário. None se não houver."""
    valores = [float(v.replace(".", "").replace(",", ".")) for v in _VALOR.findall(texto or "")]
    valores = [v for v in valores if 500 <= v <= 100_000]  # taxas de inscrição e lixo ficam de fora
    return max(valores) if valores else None
