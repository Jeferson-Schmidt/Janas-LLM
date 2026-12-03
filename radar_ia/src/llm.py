"""Cliente do janas-server: JSON validado por schema (avaliação) e embeddings (pré-seleção)."""

from __future__ import annotations

import json
import math
import os
import re
import time

from openai import OpenAI


def reasoning_body(think: bool) -> dict:
    return {"reasoning_effort": "medium" if think else "none", "chat_template_kwargs": {"enable_thinking": think}}


class ServidorFora(Exception):
    pass


class JanasLLM:
    def __init__(self, base_url: str | None = None, model: str | None = None, api_key: str | None = None) -> None:
        self.base_url = base_url or os.environ.get("JANAS_BASE_URL") or "http://127.0.0.1:8080/v1"
        self.model = model if model is not None else os.environ.get("JANAS_MODEL", "")
        self.modelo_embed = ""
        self.api = OpenAI(base_url=self.base_url, api_key=api_key or os.environ.get("JANAS_API_KEY") or "not-needed",
                          timeout=900, max_retries=0)
        self.tokens = {"lidos": 0, "gerados": 0, "chamadas": 0, "segundos": 0.0, "embeddings": 0}

    def health(self) -> str:
        """Confere o servidor; escolhe o modelo de chat e anota o de embeddings, se houver."""
        try:
            ids = [m.id for m in self.api.with_options(timeout=5).models.list().data]
        except Exception as exc:
            raise ServidorFora(f"janas-server não respondeu em {self.base_url}: {exc}") from exc
        chat = [i for i in ids if "embed" not in i.lower()]
        embed = [i for i in ids if "embed" in i.lower()]
        if not chat:
            raise ServidorFora("o janas-server não tem modelo de chat carregado")
        if not self.model:
            self.model = chat[0]
        self.modelo_embed = embed[0] if embed else ""
        return self.model

    @property
    def tem_embeddings(self) -> bool:
        return bool(self.modelo_embed)

    def embed(self, textos: list[str], lote: int = 16) -> list[list[float]]:
        vetores: list[list[float]] = []
        for i in range(0, len(textos), lote):
            r = self.api.embeddings.create(model=self.modelo_embed, input=textos[i:i + lote])
            vetores += [d.embedding for d in sorted(r.data, key=lambda d: d.index)]
            self.tokens["embeddings"] += len(textos[i:i + lote])
        return vetores

    def json(self, sistema: str, usuario: str, schema: dict, max_tokens: int = 700,
             max_tokens_retry: int = 1500) -> tuple[dict | None, str]:
        if not self.model:
            self.health()
        bruto, motivo = "", ""
        for limite in (max_tokens, max_tokens_retry):
            inicio = time.perf_counter()
            r = self.api.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
                temperature=0.1, max_tokens=limite,
                extra_body={**reasoning_body(False), "response_format": {
                    "type": "json_schema", "json_schema": {"name": "avaliacao", "schema": schema, "strict": True}}},
            )
            self.tokens["segundos"] += time.perf_counter() - inicio
            self.tokens["chamadas"] += 1
            if r.usage:
                self.tokens["lidos"] += r.usage.prompt_tokens or 0
                self.tokens["gerados"] += r.usage.completion_tokens or 0
            bruto, motivo = r.choices[0].message.content or "", r.choices[0].finish_reason or ""
            obj = _ler_json(bruto)
            if obj is not None and motivo != "length":
                return obj, motivo
        return None, motivo


def cosseno(a: list[float], b: list[float]) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def _ler_json(texto: str) -> dict | None:
    for candidato in (texto, *re.findall(r"\{.*\}", texto, flags=re.DOTALL)):
        try:
            obj = json.loads(candidato)
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict):
            return obj
    return None
