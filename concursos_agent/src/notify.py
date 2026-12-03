"""Monta a lista do dia e entrega pelo Telegram (com cópia em data\\listas)."""

from __future__ import annotations

import html
import json
import os
from datetime import date, datetime
from pathlib import Path

import httpx

from .rules import ItemLista, cargos_relevantes

LIMITE_TELEGRAM = 3900  # a API aceita 4096 caracteres por mensagem


class EntregaFalhou(Exception):
    pass


def _br(d: str | date | None) -> str:
    if not d:
        return "?"
    d = d if isinstance(d, date) else date.fromisoformat(d)
    return d.strftime("%d/%m/%Y")


def _reais(v: float | None) -> str:
    return "" if not v else "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def bloco_edital(row, abre_em: date | None = None, prorrogado: bool = False, cfg: dict | None = None) -> str:
    e = html.escape
    cfg = cfg or {}
    cargos = cargos_relevantes(row, cfg) if cfg else json.loads(row["cargos_json"] or "[]")
    # Primeiro quem paga o mínimo (maior salário antes), depois os sem salário informado.
    cargos = sorted(cargos, key=lambda c: (c.get("salario") is None, -(c.get("salario") or 0)))
    linhas = [f"<b>{e(row['orgao'])}</b> ({e(row['uf'] or '?')})"]
    provas = json.loads(row["ufs_provas_json"] or "[]") if "ufs_provas_json" in row.keys() else []
    if provas:
        linhas.append(f"Provas em: {e(', '.join(provas))}")
    for c in cargos[:6]:
        partes = [e(c["nome"])]
        if c.get("salario"):
            partes.append(_reais(c["salario"]))
        if c.get("vagas"):
            partes.append(f"{c['vagas']} vaga{'s' if c['vagas'] > 1 else ''}")
        elif c.get("cadastro_reserva"):
            partes.append("cadastro reserva")
        linhas.append("• " + " — ".join(partes))
    if len(cargos) > 6:
        linhas.append(f"• … e mais {len(cargos) - 6} cargo(s) dentro dos filtros")
    listagem = row["salario_listagem"] or (row["salario_max"] if not cargos else None)
    if not any(c.get("salario") for c in cargos):
        nota = "salário por cargo não informado na notícia"
        linhas.append(f"<i>{nota}" + (f"; até {_reais(listagem)}" if listagem else "") + "</i>")
    total = row["cargos_total"]
    if total and total > len(cargos):
        linhas.append(f"<i>{len(cargos)} de {total} cargos do edital dentro dos filtros</i>")
    prazo = f"até {_br(row['prazo_fim'])}" + (f" às {row['prazo_fim_hora']}" if row["prazo_fim_hora"] else "")
    if prorrogado:
        prazo = f"<b>prorrogadas</b> de {_br(row['prazo_notificado'])} para {_br(row['prazo_fim'])}"
    elif abre_em:
        prazo = f"<b>abrem em {_br(abre_em)}</b>, " + prazo
    linhas.append(f"Inscrições: {prazo}")
    extra = [x for x in (f"Banca: {e(row['banca'])}" if row["banca"] else "",
                         f"Edital {e(row['numero'])}" if row["numero"] else "") if x]
    if extra:
        linhas.append(" | ".join(extra))
    linhas.append(f'<a href="{e(row["url_edital"] or "", quote=True)}">Ver edital / notícia</a>')
    return "\n".join(linhas)


def montar(itens: list[ItemLista], prorrogados: list, dia: date, cfg: dict | None = None) -> list[str]:
    """Mensagens HTML do Telegram, cada uma abaixo do limite de tamanho."""
    blocos = [f"<b>Editais de concursos — {dia:%d/%m/%Y}</b>\n{len(itens)} novo(s)"
              + (f", {len(prorrogados)} prorrogado(s)" if prorrogados else "")]
    blocos += [bloco_edital(i.row, i.abre_em, cfg=cfg) for i in itens]
    if prorrogados:
        blocos.append("<b>Prazos prorrogados</b> (editais já enviados)")
        blocos += [bloco_edital(r, prorrogado=True, cfg=cfg) for r in prorrogados]
    if not itens and not prorrogados:
        blocos.append("Nenhum edital novo nem prorrogação hoje.")
    mensagens, atual = [], ""
    for b in blocos:
        if atual and len(atual) + len(b) + 2 > LIMITE_TELEGRAM:
            mensagens.append(atual)
            atual = ""
        atual = f"{atual}\n\n{b}" if atual else b
    if atual:
        mensagens.append(atual)
    return mensagens


def salvar_copia(mensagens: list[str], pasta: Path, momento: datetime) -> Path:
    """Cópia legível da lista (mostrada na interface web)."""
    import re

    pasta.mkdir(parents=True, exist_ok=True)
    arquivo = pasta / f"{momento:%Y-%m-%d_%H%M}.txt"
    texto = "\n\n".join(mensagens)
    texto = re.sub(r'<a href="([^"]*)">[^<]*</a>', r"\1", texto)
    texto = html.unescape(re.sub(r"</?[bi]>", "", texto))
    arquivo.write_text(texto, encoding="utf-8")
    return arquivo


def telegram_configurado() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID"))


def enviar_telegram(mensagens: list[str]) -> None:
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat:
        raise EntregaFalhou("Telegram não configurado: preencha TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env")
    from . import net  # noqa: F401  (carrega o truststore: certificados do Windows)

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    with httpx.Client(timeout=30) as c:
        for texto in mensagens:
            try:
                r = c.post(url, json={"chat_id": chat, "text": texto, "parse_mode": "HTML",
                                      "disable_web_page_preview": True})
            except httpx.HTTPError as exc:
                raise EntregaFalhou(f"falha de rede ao falar com o Telegram: {type(exc).__name__}") from exc
            try:
                corpo = r.json()
            except ValueError:
                corpo = {}
            if r.status_code != 200 or not corpo.get("ok"):
                # O token fica fora da mensagem de erro.
                raise EntregaFalhou(f"Telegram recusou ({r.status_code}): {str(corpo.get('description', ''))[:200]}")
