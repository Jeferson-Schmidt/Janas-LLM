"""
robots.txt (RFC 9309), com curingas: '*' (qualquer sequência) e '$' (fim).

O robotparser do Python não entende curingas: "Disallow: /*.pdf" (PCI)
passaria a valer só para um caminho que começasse literalmente com "/*.pdf".

Regras de acesso usadas (conservadoras):
  - 200 com regras: aplica o grupo do nosso agente, senão o de '*';
  - 200 sem regras (ex.: o site devolve a página inicial no lugar): tudo permitido;
  - 401/403: tudo proibido (o site recusa robôs);
  - outros 4xx (ex.: 404, sem robots.txt): tudo permitido;
  - 5xx ou falha de rede: tudo proibido nesta execução (tenta de novo amanhã).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Regras:
    permitir_tudo: bool = False
    proibir_tudo: bool = False
    regras: list[tuple[bool, re.Pattern, int]] = field(default_factory=list)  # (allow, padrão, tamanho)

    def permite(self, caminho: str) -> bool:
        if self.proibir_tudo:
            return False
        if self.permitir_tudo or not self.regras:
            return True
        melhor: tuple[int, bool] | None = None
        for allow, padrao, tamanho in self.regras:
            if padrao.match(caminho):
                # Vence a regra mais longa; empate: Allow vence.
                if melhor is None or tamanho > melhor[0] or (tamanho == melhor[0] and allow):
                    melhor = (tamanho, allow)
        return True if melhor is None else melhor[1]


def _padrao(caminho: str) -> re.Pattern:
    fim = caminho.endswith("$")
    corpo = re.escape(caminho.rstrip("$")).replace(r"\*", ".*")
    return re.compile(corpo + ("$" if fim else ""))


def interpretar(texto: str, agente: str) -> Regras:
    """Escolhe o grupo cujo User-agent contém o nome do agente; senão o grupo '*'."""
    grupos: list[tuple[list[str], list[tuple[bool, str]]]] = []
    agentes_atual: list[str] = []
    regras_atual: list[tuple[bool, str]] = []
    ultimo_foi_agente = False
    for linha in texto.splitlines():
        linha = linha.split("#", 1)[0].strip()
        if ":" not in linha:
            continue
        chave, valor = (x.strip() for x in linha.split(":", 1))
        chave = chave.lower()
        if chave == "user-agent":
            if not ultimo_foi_agente and (agentes_atual or regras_atual):
                grupos.append((agentes_atual, regras_atual))
                agentes_atual, regras_atual = [], []
            agentes_atual.append(valor.lower())
            ultimo_foi_agente = True
        elif chave in ("allow", "disallow"):
            ultimo_foi_agente = False
            if agentes_atual:
                regras_atual.append((chave == "allow", valor))
        else:
            ultimo_foi_agente = False
    if agentes_atual or regras_atual:
        grupos.append((agentes_atual, regras_atual))

    nome = agente.lower()
    escolhido = next((r for a, r in grupos if any(x != "*" and x in nome for x in a)), None)
    if escolhido is None:
        escolhido = next((r for a, r in grupos if "*" in a), [])
    regras = Regras()
    for allow, caminho in escolhido:
        if not caminho:
            continue  # "Disallow:" vazio = nada proibido
        regras.regras.append((allow, _padrao(caminho), len(caminho)))
    return regras


def de_resposta(status: int | None, conteudo: str, tipo: str, agente: str) -> Regras:
    if status is None or status >= 500:
        return Regras(proibir_tudo=True)
    if status in (401, 403):
        return Regras(proibir_tudo=True)
    if status >= 400:
        return Regras(permitir_tudo=True)
    if "html" in (tipo or "").lower() and "user-agent" not in conteudo.lower():
        return Regras(permitir_tudo=True)  # o site devolveu uma página, não um robots.txt
    return interpretar(conteudo, agente)
