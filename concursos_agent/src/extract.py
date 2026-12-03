"""
Extração com o modelo local: texto da notícia -> JSON do edital, e validação.

Validação (regra do CLAUDE.md): datas e salários extraídos precisam aparecer
literalmente no texto-fonte. O que não aparecer é descartado e anotado em
'avisos'; prazo final sem confirmação no texto cai para o da listagem ou,
sem ele, o edital vai para revisão manual.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from .sources import ESTADOS, UFS, Anuncio, uf_do_texto

MAX_CHARS = 12000  # ~3-4 mil tokens: a notícia inteira cabe com folga
MAX_CARGOS = 15    # prefeituras chegam a 40+ cargos: a lista inteira estourava o limite de tokens

SISTEMA = (
    "Você extrai dados de editais de concursos públicos brasileiros a partir do texto fornecido. "
    "Use SOMENTE o que está escrito no texto; nunca invente. Campo ausente no texto = null. "
    "Datas no formato AAAA-MM-DD. prazo_inicio e prazo_fim são o período de INSCRIÇÃO (não de "
    "isenção, prova ou resultado). prazo_fim_hora só se o texto disser o horário de encerramento "
    "das inscrições (HH:MM). Salário é a remuneração inicial mensal do cargo, em reais, como número "
    "(ex.: 10354.29). Se o texto der só uma faixa geral ('de R$ X a R$ Y'), use-a nos cargos "
    "quando der para saber qual é qual; senão deixe o salário do cargo null. numero_edital é o "
    "número do edital (ex.: '01/2026'). banca é a organizadora do concurso. orgao é quem abre "
    "as vagas (prefeitura, câmara, tribunal, universidade...), NUNCA a banca organizadora "
    "(FEPESE, Legalle, Objetiva, FGV etc. são bancas). "
    "uf é a sigla do estado ONDE FICAM AS VAGAS. Use 'BR' quando as vagas forem em vários estados "
    "ou em todo o país (concursos nacionais, órgãos federais com lotação em várias unidades da "
    "federação). Se o texto não disser onde ficam as vagas, use o estado da sede do órgão: é o "
    "ÚNICO campo em que você pode usar seu conhecimento, por exemplo Universidade Federal de "
    "Santa Maria = RS, Universidade Federal do Pampa = RS. "
    "ufs_provas: siglas dos estados onde haverá provas, SOMENTE se o texto listar as cidades ou "
    "estados de prova (ex.: 'provas em Porto Alegre (RS) e Curitiba (PR)' -> ['RS', 'PR']); "
    "lista vazia se o texto não disser."
)

_ANULAVEL_STR = {"type": ["string", "null"]}
_ANULAVEL_INT = {"type": ["integer", "null"]}
_ANULAVEL_NUM = {"type": ["number", "null"]}

SCHEMA = {
    "type": "object",
    "properties": {
        "orgao": {"type": "string"},
        "uf": _ANULAVEL_STR,
        "banca": _ANULAVEL_STR,
        "numero_edital": _ANULAVEL_STR,
        "ano": _ANULAVEL_INT,
        "prazo_inicio": _ANULAVEL_STR,
        "prazo_fim": _ANULAVEL_STR,
        "prazo_fim_hora": _ANULAVEL_STR,
        "ufs_provas": {"type": "array", "items": {"type": "string"}, "maxItems": 27},
        "cargos_total": {"type": "integer"},
        "cargos": {
            "type": "array",
            "maxItems": MAX_CARGOS,
            "items": {
                "type": "object",
                "properties": {
                    "nome": {"type": "string"},
                    "vagas": _ANULAVEL_INT,
                    "cadastro_reserva": {"type": "boolean"},
                    "salario": _ANULAVEL_NUM,
                    "escolaridade": _ANULAVEL_STR,
                },
                "required": ["nome", "vagas", "cadastro_reserva", "salario", "escolaridade"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["orgao", "uf", "banca", "numero_edital", "ano", "prazo_inicio", "prazo_fim",
                 "prazo_fim_hora", "ufs_provas", "cargos_total", "cargos"],
    "additionalProperties": False,
}

MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro"]


@dataclass
class Extracao:
    orgao: str
    uf: str
    banca: str | None = None
    numero_edital: str | None = None
    ano: int | None = None
    prazo_inicio: date | None = None
    prazo_fim: date | None = None
    prazo_fim_hora: str | None = None
    fonte_prazo: str = ""             # "texto" | "listagem" | ""
    cargos: list[dict] = field(default_factory=list)   # só os cargos dentro dos filtros
    cargos_total: int | None = None   # quantos cargos o edital tem ao todo
    ufs_provas: list[str] = field(default_factory=list)  # estados com prova (confirmados no texto)
    salario_max: float | None = None  # maior salário entre os cargos extraídos
    avisos: list[str] = field(default_factory=list)
    falha_bruto: str = ""             # resposta do modelo quando o JSON falhou
    falha_motivo: str = ""            # finish_reason da última tentativa


def _norm_texto(t: str) -> str:
    return " ".join(t.lower().replace("º", "").replace("°", "").split())


def data_no_texto(d: date, texto: str) -> bool:
    """A data aparece escrita no texto? (14/12/2026, 14/12, 14 de dezembro [de 2026])."""
    t = _norm_texto(texto)
    mes = MESES[d.month - 1]
    padroes = [
        rf"\b0?{d.day}/0?{d.month}/{d.year}\b",
        rf"\b0?{d.day}/0?{d.month}\b",
        rf"\b0?{d.day}\s+de\s+{mes}\b",
        rf"\b0?{d.day}\.0?{d.month}\.{d.year}\b",
    ]
    return any(re.search(p, t) for p in padroes)


def valor_no_texto(valor: float, texto: str) -> bool:
    inteiro, cent = f"{valor:.2f}".split(".")
    com_ponto = f"{int(inteiro):,}".replace(",", ".")
    candidatos = {f"{com_ponto},{cent}", f"{inteiro},{cent}"}
    if cent == "00":
        candidatos |= {f"R$ {com_ponto}", f"R${com_ponto}", f"R$ {inteiro}"}
    return any(c in texto for c in candidatos)


def hora_no_texto(hora: str, texto: str) -> bool:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", hora or "")
    if not m:
        return False
    h, mi = int(m.group(1)), m.group(2)
    t = _norm_texto(texto)
    padroes = [rf"\b0?{h}:{mi}\b", rf"\b0?{h}h{mi}\b"] + ([rf"\b0?{h}h\b", rf"\b0?{h}\s*horas\b"] if mi == "00" else [])
    return any(re.search(p, t) for p in padroes)


_NOMES_UF = {v: k for k, v in ESTADOS.items()}


def uf_no_texto(uf: str, texto: str) -> bool:
    """A UF aparece no texto? Sigla como palavra ('(RS)', '/RS', '- RS', ' RS,') ou nome do estado."""
    if re.search(rf"(?<![A-Za-z]){uf}(?![A-Za-z])", texto):
        return True
    nome = _NOMES_UF.get(uf)
    return bool(nome and re.search(rf"\b{nome}\b", texto.lower()))


def ufs_provas_validas(bruto, texto: str, avisos: list[str]) -> list[str]:
    ufs = []
    for uf in bruto if isinstance(bruto, list) else []:
        uf = str(uf).strip().upper()
        if uf not in UFS or uf in ufs:
            continue
        if uf_no_texto(uf, texto):
            ufs.append(uf)
        else:
            avisos.append(f"UF de prova {uf} não aparece no texto; descartada")
    return ufs


def _data(valor) -> date | None:
    try:
        return date.fromisoformat(str(valor)) if valor else None
    except ValueError:
        return None


def _reais(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def criterio_cargos(cfg: dict | None) -> str:
    """Os filtros do usuário em palavras, para o modelo listar só os cargos que importam."""
    cfg = cfg or {}
    regras = []
    if cfg.get("niveis"):
        regras.append("escolaridade exigida: " + " ou ".join(cfg["niveis"]))
    if cfg.get("salario_minimo"):
        regras.append(f"salário de pelo menos {_reais(cfg['salario_minimo'])}, OU salário não informado "
                      "para aquele cargo no texto")
    if cfg.get("termos_excluir"):
        regras.append("não é vaga de " + ", ".join(cfg["termos_excluir"]))
    base = (f"Em 'cargos_total' informe quantos cargos o edital tem ao todo. Em 'cargos' liste no máximo "
            f"{MAX_CARGOS}")
    if not regras:
        return base + ", os de maior salário (ou os primeiros, se não houver salários)."
    return (base + " cargos, SOMENTE os que atendem a TODOS estes critérios: " + "; ".join(regras)
            + ". Na dúvida sobre um cargo, inclua. Se nenhum atender, 'cargos' fica vazio. "
            f"Se mais de {MAX_CARGOS} atenderem, os de maior salário.")


def montar_prompt(anuncio: Anuncio, texto: str, cfg: dict | None = None) -> str:
    return (f"Órgão (da listagem): {anuncio.orgao} ({anuncio.uf})\n"
            f"Texto do edital/notícia:\n<texto>\n{texto[:MAX_CHARS]}\n</texto>\n\n"
            f"{criterio_cargos(cfg)}\nExtraia os dados no JSON pedido.")


def validar(bruto: dict, anuncio: Anuncio, texto: str) -> Extracao:
    ex = Extracao(orgao=anuncio.orgao, uf=anuncio.uf)
    if anuncio.orgao_provisorio and str(bruto.get("orgao") or "").strip():
        ex.orgao = str(bruto["orgao"]).strip()  # FEPESE: o nome real vem do edital
    # UF da listagem (PCI, Objetiva) vale. UF deduzida por regex do texto
    # (primeiro "Cidade - UF") perde para a do modelo, que leu o edital inteiro
    # e sabe dizer "BR" para vagas em vários estados.
    uf_modelo = str(bruto.get("uf") or "").strip().upper()
    if not ex.uf or anuncio.uf_inferida:
        if uf_modelo in UFS or uf_modelo == "BR":
            ex.uf = uf_modelo
        elif not ex.uf:
            ex.uf = uf_do_texto(texto[:5000])
    ex.banca = (bruto.get("banca") or None)
    # O número da listagem da banca é mais confiável que o do modelo.
    ex.numero_edital = anuncio.numero or (bruto.get("numero_edital") or None)
    ex.ano = bruto.get("ano") if isinstance(bruto.get("ano"), int) else None

    inicio, fim = _data(bruto.get("prazo_inicio")), _data(bruto.get("prazo_fim"))
    if inicio and not data_no_texto(inicio, texto):
        ex.avisos.append(f"início {inicio:%d/%m/%Y} não aparece no texto; descartado")
        inicio = None
    if fim and not data_no_texto(fim, texto):
        ex.avisos.append(f"prazo final {fim:%d/%m/%Y} não aparece no texto; descartado")
        fim = None

    # Listagem x texto: prorrogação/reabertura recente costuma estar só na
    # listagem (a notícia pode ser a original); nesse caso vale a data maior.
    lista_fim = anuncio.prazo_fim
    if fim and lista_fim and anuncio.situacao in ("prorrogado", "reaberto") and lista_fim > fim:
        ex.avisos.append(f"listagem indica {anuncio.situacao} até {lista_fim:%d/%m/%Y}")
        fim, ex.fonte_prazo = lista_fim, "listagem"
    elif fim:
        ex.fonte_prazo = "texto"
        if lista_fim and lista_fim != fim:
            ex.avisos.append(f"listagem diz {lista_fim:%d/%m/%Y}, texto diz {fim:%d/%m/%Y}; usado o texto")
    elif lista_fim:
        fim, ex.fonte_prazo = lista_fim, "listagem"
    ex.prazo_fim = fim
    ex.prazo_inicio = inicio or anuncio.prazo_inicio
    if ex.prazo_fim and ex.prazo_inicio and ex.prazo_inicio > ex.prazo_fim:
        ex.avisos.append("início depois do fim; início descartado")
        ex.prazo_inicio = None

    hora = bruto.get("prazo_fim_hora")
    if hora and ex.fonte_prazo == "texto" and hora_no_texto(hora, texto):
        ex.prazo_fim_hora = hora
    elif anuncio.prazo_fim_hora and ex.prazo_fim == anuncio.prazo_fim:
        ex.prazo_fim_hora = anuncio.prazo_fim_hora  # horário da listagem da banca (ex.: Legalle "às 18:00")
    if ex.ano is None and ex.prazo_fim:
        ex.ano = ex.prazo_fim.year

    for c in bruto.get("cargos") or []:
        nome = str(c.get("nome") or "").strip()
        if not nome:
            continue
        salario = c.get("salario")
        if isinstance(salario, (int, float)) and salario > 0:
            if not valor_no_texto(float(salario), texto):
                ex.avisos.append(f"salário de {nome} (R$ {salario:,.2f}) não aparece no texto; descartado")
                salario = None
        else:
            salario = None
        ex.cargos.append({
            "nome": nome,
            "vagas": c.get("vagas") if isinstance(c.get("vagas"), int) else None,
            "cadastro_reserva": bool(c.get("cadastro_reserva")),
            "salario": float(salario) if salario else None,
            "escolaridade": c.get("escolaridade") or None,
        })
    ex.ufs_provas = ufs_provas_validas(bruto.get("ufs_provas"), texto, ex.avisos)
    ex.cargos = ex.cargos[:MAX_CARGOS]
    total = bruto.get("cargos_total")
    ex.cargos_total = total if isinstance(total, int) and total >= len(ex.cargos) else (len(ex.cargos) or None)
    salarios = [c["salario"] for c in ex.cargos if c["salario"]]
    ex.salario_max = max(salarios) if salarios else None
    return ex


def extrair(llm, anuncio: Anuncio, texto: str, cfg: dict | None = None) -> Extracao:
    bruto, texto_modelo, motivo = llm.json(SISTEMA, montar_prompt(anuncio, texto, cfg), SCHEMA)
    if bruto is None:
        ex = validar({}, anuncio, texto)
        ex.cargos_total = None
        ex.avisos.insert(0, f"o modelo não devolveu JSON válido (parada: {motivo or '?'})")
        ex.falha_bruto, ex.falha_motivo = texto_modelo, motivo
        return ex
    return validar(bruto, anuncio, texto)
