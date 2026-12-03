"""
Execução diária: python -m src.run_daily [--sem-envio] [--max N] [--reler-falhas]

Códigos de saída: 0 ok; 1 erro geral; 2 janas-server fora do ar; 3 entrega
falhou; 4 outra execução em andamento; 5 nenhuma fonte respondeu (todas fora, bloqueando ou proibidas).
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
from .net import Bloqueado, Http
from .pipeline import Dependencias, executar, reler_falhas, resumo_texto
from .store import Store

LOCK = settings.DATA / ".lock"
LOCK_VELHO_SEGUNDOS = 6 * 3600


class EmAndamento(Exception):
    pass


def pegar_lock() -> None:
    settings.DATA.mkdir(parents=True, exist_ok=True)
    if LOCK.exists() and time.time() - LOCK.stat().st_mtime > LOCK_VELHO_SEGUNDOS:
        LOCK.unlink()  # sobra de uma execução que morreu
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


def rodar(enviar: bool = True, max_extracoes: int | None = None, log=None,
          reler: bool = False) -> tuple[int, dict]:
    """
    Uma execução completa, com registro no banco. Usada pelo terminal e pela
    interface web. reler=True: em vez da execução normal, relê os editais cuja
    extração falhou (sem enviar nada).
    """
    settings.load_env()
    cfg = settings.load_config()
    if max_extracoes:
        cfg["max_extracoes_por_execucao"] = max_extracoes
    settings.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    arquivo_log = settings.LOGS_DIR / f"run-{datetime.now():%Y%m%d-%H%M%S}.log"
    saida = open(arquivo_log, "w", encoding="utf-8")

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
        deps = Dependencias(
            buscar_anuncios=lambda: coleta.coletar(http, cfg["fontes"], registrar),
            buscar_texto=lambda anuncio: coleta.texto(http, anuncio),
            llm=JanasLLM(),
            entregar=notify.enviar_telegram,
        )
        falhas = settings.LOGS_DIR / "falhas"
        if reler:
            resumo = reler_falhas(cfg, store, deps, falhas, log=registrar)
        else:
            resumo = executar(cfg, store, deps, settings.LISTAS_DIR, enviar=enviar, log=registrar,
                              pasta_falhas=falhas)
        registrar("fim: " + resumo_texto(resumo))
    except ServidorFora as exc:
        codigo, erro = 2, str(exc)
        registrar(f"ERRO: {exc}. Nada foi marcado como notificado.")
    except notify.EntregaFalhou as exc:
        codigo, erro = 3, str(exc)
        registrar(f"ERRO na entrega: {exc}. Os editais continuam pendentes para a próxima execução.")
    except (Bloqueado, coleta.NenhumaFonte) as exc:
        codigo, erro = 5, str(exc)
        registrar(f"ERRO: nenhuma fonte respondeu ({exc}). Não insistir; tentar no próximo dia.")
    except Exception as exc:
        codigo, erro = 1, f"{type(exc).__name__}: {exc}"
        registrar("ERRO inesperado:\n" + traceback.format_exc())
    finally:
        resumo["log"] = str(arquivo_log)
        store.terminar_execucao(exec_id, "ok" if codigo == 0 else "erro", resumo, erro)
        store.close()
        http.close()
        soltar_lock()
        saida.close()
    return codigo, resumo


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Agente diário de editais de concursos")
    p.add_argument("--sem-envio", action="store_true", help="monta a lista mas não envia nem marca notificado")
    p.add_argument("--max", type=int, default=None, help="limite de editais lidos pelo modelo nesta execução")
    p.add_argument("--reler-falhas", action="store_true",
                   help="relê só os editais cuja extração falhou (não envia nada)")
    args = p.parse_args(argv)
    codigo, _ = rodar(enviar=not args.sem_envio, max_extracoes=args.max, reler=args.reler_falhas)
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
