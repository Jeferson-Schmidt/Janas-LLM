"""Caminhos, .env e config.yaml."""

from __future__ import annotations

import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DB_PATH = DATA / "editais.db"
LISTAS_DIR = DATA / "listas"
LOGS_DIR = DATA / "logs"
CONFIG_PATH = ROOT / "config.yaml"
TOKEN_PATH = DATA / ".token"

FUSO = "America/Sao_Paulo"
USER_AGENT = "concursos_agent/0.1 (uso pessoal; agente diario de editais)"

DEFAULTS: dict = {
    # Fontes consultadas (ver src/coleta.py). "dou" só funciona com INLABS_EMAIL/INLABS_SENHA no .env.
    "fontes": ["pci", "legalle", "objetiva", "fepese", "dou"],
    "salario_minimo": None,
    "orgaos_incluir": [],
    "orgaos_excluir": [],
    "ufs": [],
    "incluir_nacionais": True,
    # Concurso de qualquer UF (ou nacional) entra se tiver PROVA em alguma das
    # UFs do filtro (ex.: federal com sede no DF e prova em Porto Alegre).
    "incluir_provas_nas_ufs": True,
    "niveis": [],
    # Termos que indicam que não é vaga de emprego (título ou cargo). Edital
    # cujos cargos são todos desse tipo fica fora da lista.
    "termos_excluir": ["mestrado", "mestrando", "doutorado", "doutorando", "pós-graduação", "bolsista",
                       "oferta de bolsas", "estágio", "estagiário"],
    "max_extracoes_por_execucao": 60,
    "intervalo_requisicoes": 3,
    "avisar_lista_vazia": False,
    # Limpeza a cada execução: apaga editais vencidos há mais de N dias (0 = no
    # dia seguinte ao vencimento). A folga deixa reconhecer uma prorrogação
    # anunciada logo depois do prazo, em vez de reenviar o edital como novo.
    "limpar_vencidos_apos_dias": 7,
    # Revisão manual sem prazo (nunca vence): apaga depois de N dias parada.
    "limpar_revisao_apos_dias": 30,
}


def load_env(path: Path | None = None) -> None:
    """Lê o .env (CHAVE=valor) sem sobrescrever variáveis já definidas."""
    path = path or ROOT / ".env"
    if not path.exists():
        return
    for linha in path.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


def normalize_config(bruto: dict | None) -> dict:
    cfg = dict(DEFAULTS)
    for chave, valor in (bruto or {}).items():
        if chave in DEFAULTS:
            cfg[chave] = valor
    for lista in ("fontes", "orgaos_incluir", "orgaos_excluir", "ufs", "niveis", "termos_excluir"):
        cfg[lista] = [str(x).strip() for x in (cfg[lista] or []) if str(x).strip()]
    cfg["ufs"] = [u.upper() for u in cfg["ufs"]]
    cfg["fontes"] = [f.lower() for f in cfg["fontes"]]
    if cfg["salario_minimo"] in ("", 0):
        cfg["salario_minimo"] = None
    if cfg["salario_minimo"] is not None:
        cfg["salario_minimo"] = float(cfg["salario_minimo"])
    cfg["max_extracoes_por_execucao"] = max(1, int(cfg["max_extracoes_por_execucao"]))
    cfg["intervalo_requisicoes"] = max(1.0, float(cfg["intervalo_requisicoes"]))
    cfg["limpar_vencidos_apos_dias"] = max(0, int(cfg["limpar_vencidos_apos_dias"]))
    cfg["limpar_revisao_apos_dias"] = max(1, int(cfg["limpar_revisao_apos_dias"]))
    cfg["incluir_nacionais"] = bool(cfg["incluir_nacionais"])
    cfg["incluir_provas_nas_ufs"] = bool(cfg["incluir_provas_nas_ufs"])
    cfg["avisar_lista_vazia"] = bool(cfg["avisar_lista_vazia"])
    return cfg


def load_config(path: Path | None = None) -> dict:
    path = path or CONFIG_PATH
    bruto = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
    return normalize_config(bruto)


def save_config(cfg: dict, path: Path | None = None) -> dict:
    """Grava só as chaves conhecidas, já validadas (usado pela interface web)."""
    path = path or CONFIG_PATH
    cfg = normalize_config(cfg)
    cabecalho = ("# Filtros e opções do agente de editais (gravado pela interface web;\n"
                 "# os comentários originais estão em config.yaml.example).\n")
    path.write_text(cabecalho + yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return cfg
