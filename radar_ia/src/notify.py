"""Monta o resumo do dia e entrega pelo Telegram (com cópia em data\\listas)."""

from __future__ import annotations

import html
import json
import os
import re
from datetime import date, datetime
from pathlib import Path

import httpx

LIMITE_TELEGRAM = 3900
SECOES = [("artigo", "📄 Artigos (preprints)"), ("publicado", "📚 Publicados em revistas e conferências"),
          ("laboratorio", "🏢 Laboratórios de IA"), ("noticia", "📰 Notícias")]
ROTULO_LINK = {"artigo": "arXiv", "publicado": "artigo", "laboratorio": "post", "noticia": "notícia"}


class EntregaFalhou(Exception):
    pass


def bloco(row) -> str:
    e = html.escape
    sinais = json.loads(row["sinais_json"] or "{}")
    cabeca = f"<b>{e(row['titulo'])}</b>"
    meta = [f"nota {row['nota']:.1f}".replace(".", ",")]
    if row["tema"] and row["tema"] != "outro":
        meta.append(e(row["tema"]))
    if row["contribuicao"]:
        meta.append(e(row["contribuicao"]))
    origem = sinais.get("veiculo") or (row["fonte"] if row["tipo"] in ("laboratorio", "noticia") else "")
    if origem:
        meta.append(e(origem))
    linhas = [cabeca, "<i>" + " · ".join(meta) + "</i>"]
    if row["resumo_pt"]:
        linhas.append(e(row["resumo_pt"]))
    if row["por_que"]:
        linhas.append(f"<b>Por que importa:</b> {e(row['por_que'])}")
    link = f'<a href="{e(row["url"], quote=True)}">{ROTULO_LINK.get(row["tipo"], "link")}</a>'
    if sinais.get("votos_hf"):
        link += f" · 👍 {sinais['votos_hf']} no Hugging Face"
    linhas.append(link)
    return "\n".join(linhas)


def montar(destaques: list, dia: date) -> list[str]:
    blocos = [f"🧠 <b>Radar de IA — {dia:%d/%m/%Y}</b>\n{len(destaques)} destaque(s)"]
    for tipo, titulo in SECOES:
        do_tipo = [r for r in destaques if r["tipo"] == tipo]
        if do_tipo:
            blocos.append(f"<b>{titulo}</b>")
            blocos += [bloco(r) for r in do_tipo]
    if not destaques:
        blocos.append("Nada acima da nota mínima hoje.")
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
    pasta.mkdir(parents=True, exist_ok=True)
    arquivo = pasta / f"{momento:%Y-%m-%d_%H%M}.txt"
    texto = "\n\n".join(mensagens)
    texto = re.sub(r'<a href="([^"]*)">[^<]*</a>', r"\1", texto)
    arquivo.write_text(html.unescape(re.sub(r"</?[bi]>", "", texto)), encoding="utf-8")
    return arquivo


def _credenciais() -> tuple[str, str]:
    """Bot próprio do radar (RADAR_TELEGRAM_*) ou o mesmo do agente de editais (TELEGRAM_*)."""
    token = os.environ.get("RADAR_TELEGRAM_BOT_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat = os.environ.get("RADAR_TELEGRAM_CHAT_ID") or os.environ.get("TELEGRAM_CHAT_ID", "")
    return token, chat


def telegram_configurado() -> bool:
    return all(_credenciais())


def destinatarios(chat: str) -> list[str]:
    """CHAT_ID pode ter vários ids separados por vírgula (ou ponto e vírgula/espaço)."""
    vistos: list[str] = []
    for parte in re.split(r"[,;\s]+", chat or ""):
        if parte and parte not in vistos:
            vistos.append(parte)
    return vistos


def _enviar_um(c: httpx.Client, token: str, chat: str, mensagens: list[str]) -> None:
    for texto in mensagens:
        try:
            r = c.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       json={"chat_id": chat, "text": texto, "parse_mode": "HTML", "disable_web_page_preview": True})
        except httpx.HTTPError as exc:
            raise EntregaFalhou(f"falha de rede ao falar com o Telegram: {type(exc).__name__}") from exc
        try:
            corpo = r.json()
        except ValueError:
            corpo = {}
        if r.status_code != 200 or not corpo.get("ok"):
            raise EntregaFalhou(f"Telegram recusou ({r.status_code}): {str(corpo.get('description', ''))[:200]}")


def enviar_telegram(mensagens: list[str]) -> list[str]:
    """Envia a cada destinatário. Conta como entregue se ao menos um recebeu;
    devolve os avisos de quem falhou (ex.: bloqueou o bot). Só falha se todos falharem."""
    token, chat = _credenciais()
    chats = destinatarios(chat)
    if not token or not chats:
        raise EntregaFalhou("Telegram não configurado: preencha TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env")
    from . import net  # noqa: F401  (carrega o truststore)

    avisos: list[str] = []
    with httpx.Client(timeout=30) as c:
        for destino in chats:
            try:
                _enviar_um(c, token, destino, mensagens)
            except EntregaFalhou as exc:
                avisos.append(f"chat {destino}: {exc}")
    if len(avisos) == len(chats):
        raise EntregaFalhou("; ".join(avisos))
    return avisos
