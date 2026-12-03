"""Regras da lista: prazo ativo, filtros de salário/órgão/UF/nível e prorrogações."""

from __future__ import annotations

import fnmatch
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from .dedupe import normalizar
from .settings import FUSO
from .sources import Anuncio

TZ = ZoneInfo(FUSO)


def agora() -> datetime:
    return datetime.now(TZ)


def fim_das_inscricoes(prazo_fim: str | date, hora: str | None) -> datetime:
    """Prazo final inclusivo: até 23:59 do dia, ou até o horário que o edital disser."""
    d = prazo_fim if isinstance(prazo_fim, date) else date.fromisoformat(prazo_fim)
    h, m = (int(x) for x in hora.split(":")) if hora else (23, 59)
    return datetime.combine(d, time(h, m, 59), TZ)


def ativo(prazo_fim: str | date | None, hora: str | None, momento: datetime) -> bool:
    return bool(prazo_fim) and fim_das_inscricoes(prazo_fim, hora) >= momento


# ------------------------------------------------------------------ filtros

def _canonico(texto: str) -> str:
    """'Prefeitura (Municipal) de X', 'Município de X', 'PM X' -> 'municipio x' (nome ou padrão)."""
    return _PREFIXO_MUNICIPIO.sub("municipio", normalizar(texto), count=1)


_PREFIXO_MUNICIPIO = re.compile(r"^(prefeitura municipal|prefeitura do municipio|prefeitura|municipio|pm)( de| do| da)?\b")


def _orgao_ok(orgao: str, cfg: dict) -> bool:
    # O nome é comparado como veio e na forma canônica: "Prefeitura*" também
    # pega "Município de X" (bancas) e "PM X" (FEPESE), mas não "Câmara de X".
    nomes = {normalizar(orgao), _canonico(orgao)}

    def casa(padroes: list[str]) -> bool:
        # Com *: padrão de nome inteiro ("TRT*", "*Joinville*"). Sem *: trecho do nome.
        for p in padroes:
            if "*" in p:
                partes = p.split("*")
                literal = "*".join(normalizar(x) for x in partes)
                canonica = "*".join([_canonico(partes[0]) if partes[0].strip() else ""]
                                    + [normalizar(x) for x in partes[1:]])
                if any(fnmatch.fnmatchcase(n, f) for n in nomes for f in {literal, canonica}):
                    return True
            else:
                formas = {normalizar(p), _canonico(p)} - {""}
                if any(f in n for n in nomes for f in formas):
                    return True
        return False

    if cfg["orgaos_excluir"] and casa(cfg["orgaos_excluir"]):
        return False
    return not cfg["orgaos_incluir"] or casa(cfg["orgaos_incluir"])


def _uf_ok(uf: str, cfg: dict, ufs_provas: list[str] | None = None) -> bool:
    if not cfg["ufs"]:
        return True
    # Prova em alguma UF do filtro: entra, seja qual for a UF das vagas.
    if cfg.get("incluir_provas_nas_ufs") and ufs_provas and set(ufs_provas) & set(cfg["ufs"]):
        return True
    if uf == "BR":
        return cfg["incluir_nacionais"]
    if not uf:
        return False  # UF desconhecida mesmo depois da leitura: com filtro de UF, fica fora
    return uf.upper() in cfg["ufs"]


def _niveis_ok(niveis: list[str], cfg: dict) -> bool:
    if not cfg["niveis"]:
        return True
    if not niveis:
        return True  # sem informação: não descarta
    desejados = {normalizar(n) for n in cfg["niveis"]}
    return any(any(d in normalizar(n) for d in desejados) for n in niveis)


def _salario_ok(salarios: list[float], algum_sem_salario: bool, salario_listagem: float | None, cfg: dict) -> bool:
    """
    Passa se algum cargo conhecido paga o mínimo. Se houver cargo sem salário
    no texto, o "até R$ X" da listagem decide por ele: com 'até R$ 10.924' e só
    o Motorista com salário conhecido (R$ 4.912), outro cargo pode pagar mais.
    """
    minimo = cfg["salario_minimo"]
    if minimo is None:
        return True
    if salarios and max(salarios) >= minimo:
        return True
    if algum_sem_salario:
        return salario_listagem is None or salario_listagem >= minimo
    return False


def tem_termo_excluido(texto: str, cfg: dict) -> bool:
    t = normalizar(texto)
    return any(re.search(rf"\b{re.escape(normalizar(x))}", t) for x in cfg.get("termos_excluir") or [] if normalizar(x))


def pre_filtro(a: Anuncio, cfg: dict, hoje: date, checar_uf: bool = True) -> str | None:
    """Filtro barato, antes do modelo. Devolve o motivo do descarte ou None."""
    if a.situacao == "suspenso":
        return "suspenso"
    if a.prazo_fim and a.prazo_fim < hoje:
        return "prazo vencido"
    # UF ainda desconhecida (banca, DOU): decide depois de ler a página.
    # Concurso nacional com "provas nas UFs" ligado: só lendo o edital se sabe
    # onde serão as provas, então não é descartado antes.
    nacional_a_conferir = a.uf == "BR" and cfg.get("incluir_provas_nas_ufs")
    if checar_uf and a.uf and not nacional_a_conferir and not _uf_ok(a.uf, cfg):
        return "UF"
    if not a.orgao_provisorio and not _orgao_ok(a.orgao, cfg):
        return "órgão"
    if tem_termo_excluido(f"{a.titulo} {a.cargos_resumo}", cfg):
        return "não é emprego"
    if cfg["salario_minimo"] is not None and a.salario_max is not None and a.salario_max < cfg["salario_minimo"]:
        return "salário"
    if not _niveis_ok(a.niveis, cfg):
        return "nível"
    return None


def cargos_relevantes(row, cfg: dict) -> list[dict]:
    """Cargos do edital que não são bolsa/estágio etc. (termos_excluir)."""
    return [c for c in json.loads(row["cargos_json"] or "[]") if not tem_termo_excluido(c.get("nome", ""), cfg)]


def passa_filtros(row, cfg: dict) -> bool:
    todos = json.loads(row["cargos_json"] or "[]")
    cargos = cargos_relevantes(row, cfg)
    if tem_termo_excluido(row["titulo"] or "", cfg) or (todos and not cargos):
        return False  # bolsa, estágio, pós-graduação: não é vaga de emprego
    # Extração feita com os filtros no prompt: lista vazia com cargos no edital
    # = nenhum cargo dentro dos filtros.
    if not cargos and (row["cargos_total"] or 0) > 0:
        return False
    niveis = json.loads(row["niveis_json"] or "[]") + [c.get("escolaridade") or "" for c in cargos]
    salarios = [c["salario"] for c in cargos if c.get("salario")]
    algum_sem_salario = not cargos or any(not c.get("salario") for c in cargos)
    # Registros de antes da coluna salario_listagem guardavam o valor da listagem em salario_max.
    listagem = row["salario_listagem"] if row["salario_listagem"] is not None else (
        row["salario_max"] if not salarios else None)
    ufs_provas = json.loads(row["ufs_provas_json"] or "[]") if "ufs_provas_json" in row.keys() else []
    return (_uf_ok(row["uf"], cfg, ufs_provas) and _orgao_ok(row["orgao"], cfg)
            and _salario_ok(salarios, algum_sem_salario, listagem, cfg)
            and _niveis_ok([n for n in niveis if n], cfg))


# ------------------------------------------------------------ lista do dia

@dataclass
class ItemLista:
    row: object
    abre_em: date | None = None      # inscrição ainda não aberta: entra com aviso


def lista_do_dia(candidatos, cfg: dict, momento: datetime) -> list[ItemLista]:
    hoje = momento.date()
    itens = []
    for row in candidatos:
        if not ativo(row["prazo_fim"], row["prazo_fim_hora"], momento) or not passa_filtros(row, cfg):
            continue
        inicio = date.fromisoformat(row["prazo_inicio"]) if row["prazo_inicio"] else None
        itens.append(ItemLista(row, inicio if inicio and inicio > hoje else None))
    return itens


def prorrogados(notificados, cfg: dict, momento: datetime) -> list:
    """Já enviados cujo prazo final aumentou desde o envio (aviso separado, uma vez)."""
    return [r for r in notificados
            if r["prazo_notificado"] and r["prazo_fim"] and r["prazo_fim"] > r["prazo_notificado"]
            and ativo(r["prazo_fim"], r["prazo_fim_hora"], momento) and passa_filtros(r, cfg)]
