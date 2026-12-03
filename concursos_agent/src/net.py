"""
Cliente HTTP educado: certificados do Windows, User-Agent identificado,
pausa por site e robots.txt conferido antes de cada página.
"""

from __future__ import annotations

import time
from urllib.parse import urlparse, urlunparse

import truststore

# O Avast inspeciona HTTPS com uma raiz que só existe no repositório do
# Windows. truststore faz o Python usar esse repositório; a verificação TLS
# continua ligada (nunca desligar).
truststore.inject_into_ssl()

import httpx  # noqa: E402

from . import robots  # noqa: E402
from .settings import USER_AGENT  # noqa: E402


class Bloqueado(Exception):
    """O site recusou (403/429). Não insistir nem contornar: tentar outro dia."""


class Proibido(Exception):
    """O robots.txt do site não permite este endereço para o nosso agente."""


class Http:
    def __init__(self, intervalo: float = 3.0, timeout: float = 30.0, respeitar_robots: bool = True) -> None:
        self.intervalo = intervalo
        self.respeitar_robots = respeitar_robots
        self._ultimo: dict[str, float] = {}
        self._robots: dict[str, robots.Regras] = {}
        self.cliente = httpx.Client(
            timeout=timeout, follow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "pt-BR,pt;q=0.9"},
        )

    def _esperar(self, url: str) -> None:
        host = urlparse(url).netloc
        passado = time.monotonic() - self._ultimo.get(host, 0.0)
        if passado < self.intervalo:
            time.sleep(self.intervalo - passado)
        self._ultimo[host] = time.monotonic()

    def _regras(self, url: str) -> robots.Regras:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            self._esperar(url)
            try:
                r = self.cliente.get(urlunparse((p.scheme, p.netloc, "/robots.txt", "", "", "")))
                regras = robots.de_resposta(r.status_code, r.text, r.headers.get("content-type", ""), USER_AGENT)
            except httpx.HTTPError:
                regras = robots.de_resposta(None, "", "", USER_AGENT)
            self._robots[base] = regras
        return self._robots[base]

    def permitido(self, url: str) -> bool:
        if not self.respeitar_robots:
            return True
        p = urlparse(url)
        caminho = (p.path or "/") + (f"?{p.query}" if p.query else "")
        return self._regras(url).permite(caminho)

    def get(self, url: str) -> httpx.Response:
        if not self.permitido(url):
            raise Proibido(f"robots.txt de {urlparse(url).netloc} não permite {urlparse(url).path}")
        self._esperar(url)
        r = self.cliente.get(url)
        if r.status_code in (403, 429):
            raise Bloqueado(f"{urlparse(url).netloc} respondeu {r.status_code}")
        r.raise_for_status()
        return r

    def get_text(self, url: str) -> str:
        r = self.get(url)
        # Algumas páginas não declaram o charset: tenta UTF-8, senão Latin-1.
        try:
            return r.content.decode("utf-8")
        except UnicodeDecodeError:
            return r.content.decode("cp1252", errors="replace")

    def get_bytes(self, url: str, limite: int = 30_000_000) -> bytes:
        r = self.get(url)
        if len(r.content) > limite:
            raise ValueError(f"arquivo grande demais ({len(r.content) // 1_000_000} MB)")
        return r.content

    def close(self) -> None:
        self.cliente.close()
