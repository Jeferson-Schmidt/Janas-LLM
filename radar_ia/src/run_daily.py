"""
Execução diária: python -m src.run_daily [--sem-envio]

Códigos de saída: 0 ok; 1 erro geral; 2 janas-server fora do ar; 3 entrega
falhou; 4 outra execução em andamento; 5 nenhuma fonte respondeu.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
from datetime import datetime

from . import coleta, notify, settings
from .llm import JanasLLM, ServidorFora
from .net import Http
from .pipeline import Dependencias, executar, resumo_texto
from .store import Store

LOCK = settings.DATA / ".lock"
LOCK_VELHO_SEGUNDOS = 4 * 3600


class EmAndamento(Exception):
    pass


def pegar_lock() -> None:
    settings.DATA.mkdir(parents=True, exist_ok=True)
    if LOCK.exists() and time.time() - LOCK.stat().st_mtime > LOCK_VELHO_SEGUNDOS:
        LOCK.unlink()
    try:
        fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise EmAndamento("outra execução está em andamento (data\\.lock)") from exc
    os.write(fd, f"{os.getpid()} {datetime.now().isoformat()}".encode())
    os.close(fd)


def soltar_lock() -> None:
    try:
        LOCK.unlink()
    except FileNotFoundError:
        pass


def rodar(enviar: bool = True, log=None) -> tuple[int, dict]:
    settings.load_env()
    cfg = settings.load_config()
    settings.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    saida = open(settings.LOGS_DIR / f"run-{datetime.now():%Y%m%d-%H%M%S}.log", "w", encoding="utf-8")

    def registrar(msg: str) -> None:
        linha = f"{datetime.now():%H:%M:%S} {msg}"
        print(linha, flush=True)
        saida.write(linha + "\n")
        saida.flush()
        if log:
            log(linha)

    try:
        pegar_lock()
    except EmAndamento as exc:
        registrar(str(exc))
        saida.close()
        return 4, {"erro": str(exc)}

    store = Store(settings.DB_PATH)
    exec_id = store.iniciar_execucao()
    http = Http(intervalo=cfg["intervalo_requisicoes"])
    codigo, resumo, erro = 0, {}, ""
    try:
        deps = Dependencias(buscar_itens=lambda: coleta.coletar(http, cfg, registrar),
                            llm=JanasLLM(), entregar=notify.enviar_telegram)
        resumo = executar(cfg, store, deps, settings.LISTAS_DIR, enviar=enviar, log=registrar)
        registrar("fim: " + resumo_texto(resumo))
    except ServidorFora as exc:
        codigo, erro = 2, str(exc)
        registrar(f"ERRO: {exc}. Nada foi enviado.")
    except notify.EntregaFalhou as exc:
        codigo, erro = 3, str(exc)
        registrar(f"ERRO na entrega: {exc}. Os destaques continuam pendentes para a próxima execução.")
    except coleta.NenhumaFonte as exc:
        codigo, erro = 5, str(exc)
        registrar(f"ERRO: {exc}.")
    except Exception as exc:
        codigo, erro = 1, f"{type(exc).__name__}: {exc}"
        registrar("ERRO inesperado:\n" + traceback.format_exc())
    finally:
        store.terminar_execucao(exec_id, "ok" if codigo == 0 else "erro", resumo, erro)
        store.close()
        http.close()
        soltar_lock()
        saida.close()
    return codigo, resumo


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Radar de IA: artigos e novidades do dia")
    p.add_argument("--sem-envio", action="store_true", help="avalia e monta o resumo, mas não envia nem marca enviado")
    args = p.parse_args(argv)
    codigo, _ = rodar(enviar=not args.sem_envio)
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
