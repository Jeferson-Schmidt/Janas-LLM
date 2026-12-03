"""
Interface web do agente de editais: http://127.0.0.1:8091

Só escuta no próprio PC. Acesso por token (CONCURSOS_WEB_TOKEN no .env, ou
gerado em data\\.token), guardado num cookie depois do primeiro acesso.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
from collections import deque
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from . import notify, rules, run_daily, settings
from .llm import JanasLLM, ServidorFora
from .store import Store

settings.load_env()
STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "concursos_token"
STATUS_VALIDOS = {"novo", "pendente", "notificado", "descartado", "revisao_manual"}

app = FastAPI(title="Agente de editais", docs_url=None, redoc_url=None, openapi_url=None)


def token_acesso() -> str:
    token = os.environ.get("CONCURSOS_WEB_TOKEN", "").strip()
    if token:
        return token
    if settings.TOKEN_PATH.exists():
        token = settings.TOKEN_PATH.read_text(encoding="utf-8").strip()
        if token:
            return token
    settings.DATA.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(24)
    settings.TOKEN_PATH.write_text(token, encoding="utf-8")
    return token


TOKEN = token_acesso()


@app.middleware("http")
async def exigir_token(request: Request, call_next):
    caminho = request.url.path
    if caminho.startswith("/api/") and caminho != "/api/login":
        enviado = request.cookies.get(COOKIE) or request.headers.get("x-token") or ""
        if not hmac.compare_digest(enviado.encode(), TOKEN.encode()):
            return JSONResponse({"erro": "não autenticado"}, status_code=401)
    return await call_next(request)


def _store() -> Store:
    return Store(settings.DB_PATH)


def _edital(row) -> dict:
    d = dict(row)
    for campo in ("cargos_json", "niveis_json", "fontes_json", "avisos_json", "ufs_provas_json"):
        d[campo.removesuffix("_json")] = json.loads(d.pop(campo) or "[]")
    return d


# ------------------------------------------------------------------ páginas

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


# ------------------------------------------------------------------- estado

@app.get("/api/estado")
def estado():
    try:
        modelo, online = JanasLLM().health(), True
    except ServidorFora:
        modelo, online = "", False
    s = _store()
    try:
        ultima = s.execucoes(1)
        # Contagem só do que interessa: dentro dos filtros e com inscrição aberta (ou sem prazo).
        cfg = settings.load_config()
        contagem: dict = {}
        for r in s.listar(ativos_em=rules.agora().date(), limite=100000):
            if rules.passa_filtros(r, cfg):
                contagem[r["status"]] = contagem.get(r["status"], 0) + 1
        return {
            "contagem": contagem,
            "janas": {"online": online, "modelo": modelo.replace("\\", "/").rsplit("/", 1)[-1]},
            "telegram": notify.telegram_configurado(),
            "rodando": EXECUCAO["rodando"],
            "ultima_execucao": dict(ultima[0]) if ultima else None,
        }
    finally:
        s.close()


# ------------------------------------------------------------------ editais

@app.get("/api/editais")
def editais(status: str = "", q: str = "", vencidos: bool = False, fora: bool = False):
    """
    Por padrão só editais com inscrição aberta e dentro dos filtros do
    config.yaml. vencidos=true: também os que a limpeza ainda não apagou.
    fora=true: também os de fora dos filtros (ex.: editais do DOU de outros estados).
    """
    if status and status not in STATUS_VALIDOS:
        raise HTTPException(400, "status inválido")
    s = _store()
    try:
        ativos_em = None if vencidos else rules.agora().date()
        cfg = settings.load_config()
        linhas = s.listar(status or None, q.strip() or None, ativos_em=ativos_em)
        resultado = []
        for r in linhas:
            dentro = rules.passa_filtros(r, cfg)
            if dentro or fora:
                resultado.append({**_edital(r), "dentro_dos_filtros": dentro})
        return resultado
    finally:
        s.close()


@app.post("/api/editais/{edital_id}")
async def alterar_edital(edital_id: int, request: Request):
    corpo = await request.json()
    acao = corpo.get("acao")
    s = _store()
    try:
        if not s.por_id(edital_id):
            raise HTTPException(404, "edital não encontrado")
        if acao == "descartar":
            s.definir_status(edital_id, "descartado")
        elif acao == "reativar":
            s.definir_status(edital_id, "pendente")
        elif acao == "definir_prazo":
            try:
                prazo = date.fromisoformat(str(corpo.get("prazo_fim", ""))).isoformat()
            except ValueError:
                raise HTTPException(400, "prazo_fim deve ser AAAA-MM-DD") from None
            s.definir_status(edital_id, "pendente", prazo_fim=prazo)
        else:
            raise HTTPException(400, "ação inválida")
        return _edital(s.por_id(edital_id))
    finally:
        s.close()


# ------------------------------------------------------------------ filtros

@app.get("/api/config")
def ler_config():
    return settings.load_config()


@app.put("/api/config")
async def gravar_config(request: Request):
    corpo = await request.json()
    try:
        return settings.save_config({**settings.load_config(), **corpo})
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"valor inválido: {exc}") from None


# ----------------------------------------------------------------- execução

EXECUCAO: dict = {"rodando": False, "log": deque(maxlen=400), "codigo": None, "resumo": None}


def _rodar(enviar: bool, maximo: int | None, reler: bool) -> None:
    try:
        codigo, resumo = run_daily.rodar(enviar=enviar, max_extracoes=maximo, reler=reler,
                                         log=lambda linha: EXECUCAO["log"].append(linha))
        EXECUCAO["codigo"], EXECUCAO["resumo"] = codigo, resumo
    finally:
        EXECUCAO["rodando"] = False


@app.post("/api/executar")
async def executar(request: Request):
    corpo = await request.json()
    if EXECUCAO["rodando"]:
        raise HTTPException(409, "já há uma execução em andamento")
    maximo = corpo.get("max")
    maximo = int(maximo) if maximo else None
    EXECUCAO.update(rodando=True, codigo=None, resumo=None)
    EXECUCAO["log"].clear()
    threading.Thread(target=_rodar, args=(bool(corpo.get("enviar", True)), maximo, bool(corpo.get("reler"))),
                     daemon=True).start()
    return {"ok": True}


@app.get("/api/execucao")
def execucao_atual():
    return {"rodando": EXECUCAO["rodando"], "codigo": EXECUCAO["codigo"],
            "resumo": EXECUCAO["resumo"], "log": list(EXECUCAO["log"])}


@app.get("/api/execucoes")
def execucoes():
    s = _store()
    try:
        return [{**dict(r), "resumo": json.loads(r["resumo_json"] or "{}")} for r in s.execucoes(30)]
    finally:
        s.close()


# ------------------------------------------------------------------- listas

@app.get("/api/listas")
def listas():
    pasta = settings.LISTAS_DIR
    if not pasta.exists():
        return []
    return [p.name for p in sorted(pasta.glob("*.txt"), reverse=True)[:60]]


@app.get("/api/listas/{nome}")
def lista(nome: str):
    caminho = (settings.LISTAS_DIR / nome).resolve()
    if caminho.parent != settings.LISTAS_DIR.resolve() or caminho.suffix != ".txt" or not caminho.exists():
        raise HTTPException(404, "lista não encontrada")
    return {"nome": nome, "texto": caminho.read_text(encoding="utf-8")}


@app.post("/api/telegram/teste")
def telegram_teste():
    try:
        notify.enviar_telegram(["✅ Teste do agente de editais: o Telegram está configurado."])
    except notify.EntregaFalhou as exc:
        raise HTTPException(400, str(exc)) from None
    return {"ok": True}


def main() -> None:
    import uvicorn

    host = os.environ.get("CONCURSOS_WEB_HOST", "127.0.0.1")
    porta = int(os.environ.get("CONCURSOS_WEB_PORT", "8091"))
    print(f"Agente de editais: http://{host}:{porta}/?token={TOKEN}")
    uvicorn.run(app, host=host, port=porta, log_level="warning")


if __name__ == "__main__":
    main()
