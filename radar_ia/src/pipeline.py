"""
Fluxo diário do Radar de IA:
coleta (5 fontes) -> só o que é novo -> pré-nota sem o modelo (embeddings,
palavras-chave, votos) -> o modelo avalia os melhores de cada tipo ->
destaques acima da nota mínima -> Telegram -> marcar enviados (só se deu certo).
"""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

from . import notify, ranking
from .avaliar import avaliar
from .settings import FUSO
from .sources import Item

TZ = ZoneInfo(FUSO)


@dataclass
class Dependencias:
    buscar_itens: Callable[[], list[Item]]
    llm: object                           # health(), json(), embed(), tem_embeddings
    entregar: Callable[[list[str]], list[str] | None]  # devolve avisos de destinatários que falharam
    agora: Callable[[], datetime] = lambda: datetime.now(TZ)


def executar(cfg: dict, store, deps: Dependencias, pasta_listas: Path, enviar: bool = True,
             log: Callable[[str], None] = print) -> dict:
    inicio = time.perf_counter()
    momento = deps.agora()
    resumo: dict = {"coletados": 0, "novos": 0, "linha_base": 0, "avaliados": 0, "falhas": 0,
                    "destaques": 0, "enviado": False, "arquivo_lista": None}

    modelo = deps.llm.health()
    log(f"janas-server ok, modelo {modelo}; embeddings: {'sim' if deps.llm.tem_embeddings else 'não (só palavras-chave)'}")
    resumo["limpos"] = store.limpar(cfg["guardar_nao_enviados_dias"], cfg["guardar_enviados_dias"])

    itens = deps.buscar_itens()
    resumo["coletados"] = len(itens)
    novos: list[Item] = []
    fontes_sem_historico = {i.fonte for i in itens if i.sem_data and not store.tem_fonte(i.fonte)}
    for it in itens:
        if store.existe(it.chave):
            continue
        if it.sem_data and it.fonte in fontes_sem_historico:
            # Página sem data (Anthropic, Meta): na primeira vez tudo é "antigo".
            store.inserir(it, "linha_base")
            resumo["linha_base"] += 1
            continue
        novos.append(it)
    resumo["novos"] = len(novos)
    por_tipo = Counter(i.tipo for i in novos)
    log(f"{len(itens)} itens coletados; novos: {dict(por_tipo)}"
        + (f"; linha de base (primeira leitura de {', '.join(sorted(fontes_sem_historico))}): {resumo['linha_base']}"
           if resumo["linha_base"] else ""))

    if novos:
        t0 = time.perf_counter()
        ranking.pre_notas(novos, cfg["temas"], deps.llm, log)
        log(f"pré-notas calculadas em {time.perf_counter() - t0:.0f} s")
    escolhidos = ranking.escolher(novos, cfg["avaliar_por_tipo"])
    for it in novos:
        store.inserir(it, "visto")  # os escolhidos viram "avaliado" logo abaixo
    log(f"o modelo vai avaliar {len(escolhidos)} item(ns): "
        + ", ".join(f"{t} {n}" for t, n in Counter(i.tipo for i in escolhidos).items()))

    for n, it in enumerate(escolhidos, start=1):
        t0 = time.perf_counter()
        av = avaliar(deps.llm, it, cfg["temas"])
        store.gravar_avaliacao(it.chave, av)
        resumo["avaliados"] += 1
        resumo["falhas"] += av.falhou
        log(f"[{n}/{len(escolhidos)}] {it.tipo} · nota {av.nota:.1f} (rel {av.relevancia}, inov {av.inovacao}) "
            f"· {av.tema or '-'} · {it.titulo[:90]} · {time.perf_counter() - t0:.0f} s")

    destaques = store.destaques(cfg["nota_minima"], cfg["max_destaques"])
    resumo["destaques"] = len(destaques)
    log(f"destaques: {len(destaques)} (nota mínima {cfg['nota_minima']}, máximo {cfg['max_destaques']})")
    if destaques or cfg["avisar_lista_vazia"]:
        mensagens = notify.montar(destaques, momento.date())
        resumo["arquivo_lista"] = str(notify.salvar_copia(mensagens, pasta_listas, momento))
        if enviar:
            avisos = deps.entregar(mensagens) or []
            store.marcar_notificados([r["chave"] for r in destaques])
            resumo["enviado"] = True
            log(f"resumo enviado ({len(mensagens)} mensagem(ns))")
            for aviso in avisos:
                log(f"AVISO: não entregue a um destinatário: {aviso}")
        else:
            log("modo sem envio: nada foi marcado como enviado")

    resumo["tokens"] = dict(getattr(deps.llm, "tokens", {}))
    resumo["segundos"] = round(time.perf_counter() - inicio, 1)
    return resumo


def resumo_texto(resumo: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in resumo.items() if k != "arquivo_lista")
