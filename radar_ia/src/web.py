"""
Interface web do Radar de IA: http://127.0.0.1:8092 (só neste PC).
Acesso por token (RADAR_WEB_TOKEN no .env ou data\\.token), guardado em cookie.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
from collections import deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from . import notify, run_daily, settings
from .llm import JanasLLM, ServidorFora
from .store import Store

settings.load_env()
STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "radar_token"
STATUS = {"visto", "linha_base", "avaliado", "notificado", "falhou", "ignorado"}
TIPOS = {"artigo", "publicado", "laboratorio", "noticia"}

app = FastAPI(title="Radar de IA", docs_url=None, redoc_url=None, openapi_url=None)


def token_acesso() -> str:
    token = os.environ.get("RADAR_WEB_TOKEN", "").strip()
    if token:
        return token
    if settings.TOKEN_PATH.exists() and settings.TOKEN_PATH.read_text(encoding="utf-8").strip():
        return settings.TOKEN_PATH.read_text(encoding="utf-8").strip()
    settings.DATA.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(24)
    settings.TOKEN_PATH.write_text(token, encoding="utf-8")
    return token


TOKEN = token_acesso()


@app.middleware("http")
async def exigir_token(request: Request, call_next):
    if request.url.path.startswith("/api/") and request.url.path != "/api/login":
        enviado = request.cookies.get(COOKIE) or request.headers.get("x-token") or ""
        if not hmac.compare_digest(enviado.encode(), TOKEN.encode()):
            return JSONResponse({"erro": "não autenticado"}, status_code=401)
    return await call_next(request)


def _store() -> Store:
    return Store(settings.DB_PATH)


def _item(row) -> dict:
    d = dict(row)
    d["sinais"] = json.loads(d.pop("sinais_json") or "{}")
    d["categorias"] = json.loads(d.pop("categorias_json") or "[]")
    d.pop("resumo_fonte", None)
    return d


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})


@app.post("/api/login")
async def login(request: Request, response: Response):
    corpo = await request.json()
    if not hmac.compare_digest(str(corpo.get("token", "")).encode(), TOKEN.encode()):
        raise HTTPException(401, "token incorreto")
    response.set_cookie(COOKIE, TOKEN, httponly=True, samesite="strict", max_age=90 * 24 * 3600)
    return {"ok": True}


@app.get("/api/estado")
def estado():
    try:
        llm = JanasLLM()
        modelo, online, embeddings = llm.health(), True, llm.tem_embeddings
    except ServidorFora:
        modelo, online, embeddings = "", False, False
    s = _store()
    try:
        return {"contagem": s.contagem(), "rodando": EXECUCAO["rodando"], "telegram": notify.telegram_configurado(),
                "janas": {"online": online, "embeddings": embeddings,
                          "modelo": modelo.replace("\\", "/").rsplit("/", 1)[-1]}}
    finally:
        s.close()


@app.get("/api/itens")
def itens(status: str = "", tipo: str = "", q: str = ""):
    if (status and status not in STATUS) or (tipo and tipo not in TIPOS):
        raise HTTPException(400, "filtro inválido")
    s = _store()
    try:
        return [_item(r) for r in s.listar(status or None, tipo or None, q.strip() or None)]
    finally:
        s.close()


@app.post("/api/itens/ignorar")
async def ignorar(request: Request):
    chave = str((await request.json()).get("chave", ""))
    s = _store()
    try:
        s.definir_status(chave, "ignorado")
        return {"ok": True}
    finally:
        s.close()


@app.get("/api/config")
def ler_config():
    return settings.load_config()


@app.put("/api/config")
async def gravar_config(request: Request):
    try:
        return settings.save_config({**settings.load_config(), **(await request.json())})
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"valor inválido: {exc}") from None


EXECUCAO: dict = {"rodando": False, "log": deque(maxlen=500), "codigo": None}


def _rodar(enviar: bool) -> None:
    try:
        EXECUCAO["codigo"], _ = run_daily.rodar(enviar=enviar, log=lambda l: EXECUCAO["log"].append(l))
    finally:
        EXECUCAO["rodando"] = False


@app.post("/api/executar")
async def executar(request: Request):
    if EXECUCAO["rodando"]:
        raise HTTPException(409, "já há uma execução em andamento")
    enviar = bool((await request.json()).get("enviar", True))
    EXECUCAO.update(rodando=True, codigo=None)
    EXECUCAO["log"].clear()
    threading.Thread(target=_rodar, args=(enviar,), daemon=True).start()
    return {"ok": True}


@app.get("/api/execucao")
def execucao():
    return {"rodando": EXECUCAO["rodando"], "codigo": EXECUCAO["codigo"], "log": list(EXECUCAO["log"])}


@app.get("/api/execucoes")
def execucoes():
    s = _store()
    try:
        return [{**dict(r), "resumo": json.loads(r["resumo_json"] or "{}")} for r in s.execucoes(30)]
    finally:
        s.close()


@app.get("/api/listas")
def listas():
    return [p.name for p in sorted(settings.LISTAS_DIR.glob("*.txt"), reverse=True)[:60]] if settings.LISTAS_DIR.exists() else []


@app.get("/api/listas/{nome}")
def lista(nome: str):
    caminho = (settings.LISTAS_DIR / nome).resolve()
    if caminho.parent != settings.LISTAS_DIR.resolve() or caminho.suffix != ".txt" or not caminho.exists():
        raise HTTPException(404, "lista não encontrada")
    return {"nome": nome, "texto": caminho.read_text(encoding="utf-8")}


@app.post("/api/telegram/teste")
def telegram_teste():
    try:
        notify.enviar_telegram(["🧠 <b>Radar de IA</b>: o Telegram está configurado. Os destaques diários chegarão aqui."])
    except notify.EntregaFalhou as exc:
        raise HTTPException(400, str(exc)) from None
    return {"ok": True}


def main() -> None:
    import uvicorn

    host = os.environ.get("RADAR_WEB_HOST", "127.0.0.1")
    porta = int(os.environ.get("RADAR_WEB_PORT", "8092"))
    print(f"Radar de IA: http://{host}:{porta}/?token={TOKEN}")
    uvicorn.run(app, host=host, port=porta, log_level="warning")


if __name__ == "__main__":
    main()
