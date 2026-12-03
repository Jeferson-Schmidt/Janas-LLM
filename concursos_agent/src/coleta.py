"""Reúne as fontes: cada uma isolada, para que uma fora do ar não derrube as outras."""

from __future__ import annotations

from typing import Callable

from .net import Bloqueado, Proibido
from .sources import Anuncio, dou, fepese, legalle, objetiva, pci

FONTES = {m.NOME: m for m in (pci, legalle, objetiva, fepese, dou)}


class NenhumaFonte(Exception):
    pass


def coletar(http, nomes: list[str], log: Callable[[str], None]) -> list[Anuncio]:
    anuncios: list[Anuncio] = []
    ok = 0
    for nome in nomes:
        fonte = FONTES.get(nome)
        if fonte is None:
            log(f"fonte desconhecida no config.yaml: {nome}")
            continue
        try:
            lista = fonte.buscar(http)
        except dou.SemCredenciais as exc:
            log(f"fonte {nome} desligada: {exc}")
            continue
        except Proibido as exc:
            log(f"fonte {nome}: {exc}; não acessada")
            continue
        except Bloqueado as exc:
            log(f"fonte {nome} recusou o acesso ({exc}); não insistir, tenta amanhã")
            continue
        except Exception as exc:
            log(f"fonte {nome} falhou: {type(exc).__name__}: {exc}")
            continue
        ok += 1
        anuncios += lista
        log(f"fonte {nome}: {len(lista)} anúncio(s)")
    if not ok:
        raise NenhumaFonte("nenhuma fonte respondeu")
    return anuncios


def texto(http, anuncio: Anuncio) -> str:
    return FONTES[anuncio.fonte].texto(http, anuncio)
