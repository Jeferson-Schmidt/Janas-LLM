"""Cliente do janas-server (API compatível com OpenAI), no mesmo padrão do AgenteV2."""

from __future__ import annotations

import json
import os
import re
import time

from openai import OpenAI


def reasoning_body(think: bool) -> dict:
    """Liga/desliga o raciocínio por requisição (igual ao janas_client.py do AgenteV2)."""
    return {
        "reasoning_effort": "medium" if think else "none",
        "chat_template_kwargs": {"enable_thinking": think},
    }


class ServidorFora(Exception):
    pass


class JanasLLM:
    def __init__(self, base_url: str | None = None, model: str | None = None, api_key: str | None = None) -> None:
        self.base_url = base_url or os.environ.get("JANAS_BASE_URL") or "http://127.0.0.1:8080/v1"
        self.model = model if model is not None else os.environ.get("JANAS_MODEL", "")
        self.api = OpenAI(base_url=self.base_url,
                          api_key=api_key or os.environ.get("JANAS_API_KEY") or "not-needed",
                          timeout=900, max_retries=0)
        self.tokens = {"lidos": 0, "gerados": 0, "chamadas": 0, "segundos": 0.0}

    def health(self) -> str:
        """Confere o servidor e descobre o modelo. Levanta ServidorFora se não responder."""
        try:
            ids = [m.id for m in self.api.with_options(timeout=5).models.list().data]
        except Exception as exc:
            raise ServidorFora(f"janas-server não respondeu em {self.base_url}: {exc}") from exc
        # Com -Embeddings o servidor lista também o modelo de embeddings, que não conversa.
        chat = [i for i in ids if "embed" not in i.lower()]
        if not chat:
            raise ServidorFora("o janas-server não tem modelo de chat carregado")
        if not self.model:
            self.model = chat[0]
        return self.model

    def json(self, sistema: str, usuario: str, schema: dict, max_tokens: int = 1500,
             max_tokens_retry: int = 4000) -> tuple[dict | None, str, str]:
        """
        Uma resposta em JSON validado pelo schema do servidor. Se vier cortada
        ou ilegível, tenta de novo uma vez com mais tokens.
        Devolve (objeto ou None, texto bruto da última tentativa, motivo da
        parada da última tentativa: "stop", "length"...).
        """
        if not self.model:
            self.health()
        bruto, motivo = "", ""
        for limite in (max_tokens, max_tokens_retry):
            inicio = time.perf_counter()
            r = self.api.chat.completions.create(
                model=self.model,
                messages=[{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
                temperature=0.0,
                max_tokens=limite,
                extra_body={
                    **reasoning_body(False),
                    "response_format": {"type": "json_schema",
                                        "json_schema": {"name": "edital", "schema": schema, "strict": True}},
                },
            )
            self.tokens["segundos"] += time.perf_counter() - inicio
            self.tokens["chamadas"] += 1
            if r.usage:
                self.tokens["lidos"] += r.usage.prompt_tokens or 0
                self.tokens["gerados"] += r.usage.completion_tokens or 0
            escolha = r.choices[0]
            bruto, motivo = escolha.message.content or "", escolha.finish_reason or ""
            obj = _ler_json(bruto)
            if obj is not None and motivo != "length":
                return obj, bruto, motivo
        return None, bruto, motivo


def _ler_json(texto: str) -> dict | None:
    for candidato in (texto, *re.findall(r"\{.*\}", texto, flags=re.DOTALL)):
        try:
            obj = json.loads(candidato)
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict):
            return obj
    return None
