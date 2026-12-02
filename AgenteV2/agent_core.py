"""
Núcleo do agente: sessão, laço de ferramentas e compactação de contexto.

Regra que guia tudo aqui: a conversa enviada ao janas-server SÓ CRESCE NO FIM.
Os modelos usados (Qwen3.6 e Qwen3-Next) têm estado recorrente; se qualquer
mensagem antiga mudar, o servidor relê a conversa inteira do zero. Por isso:
  - a data no prompt de sistema é fixada quando a sessão nasce;
  - a lista de ferramentas é sempre a mesma (para "não usar ferramenta" usamos
    tool_choice="none" em vez de tirar as ferramentas, que mudaria o início);
  - a compactação pede o resumo acrescentando uma mensagem no fim (o servidor
    lê só ela) e depois recomeça a conversa, pequena, a partir do resumo.

Memórias separadas por sessão:
  - messages: memória de conversa, o que vai para o modelo;
  - research: memória de pesquisa, com o resultado completo de cada pesquisa
    (fontes, tempos, tokens); para a conversa vai só o resumo curto.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Awaitable, Callable

import config
import debate
import planilha
import rag
import research
from janas_client import add_usage, main_client, merge_counter, model_stats, new_counter, parse_usage, reasoning_body

Emit = Callable[[dict], Awaitable[None]]

SYSTEM_PROMPT = (
    "Você é Janas, um assistente rodando localmente no computador do usuário. "
    "Hoje é {data}. Você tem a ferramenta web_research, que pesquisa na internet, "
    "lê {paginas} páginas e devolve um resumo com as fontes. Use-a quando a pergunta "
    "depender de informação atual, de algo que pode ter mudado ou de um fato do qual "
    "você não tem certeza; para conversa comum, conhecimento estável ou cálculos, "
    "responda direto, sem pesquisar. Prefira uma pesquisa bem formulada a várias "
    "pequenas. Quando o usuário passar um link (URL) e pedir algo sobre ele, use "
    "fetch_url com esse endereço exato em vez de web_research: a busca não abre "
    "links específicos. Se fetch_url falhar, informe o erro que ela devolveu. "
    "Quando a pergunta for sobre os arquivos, documentos ou código do próprio usuário, "
    "use buscar_documentos antes de responder e cite o arquivo de cada informação. "
    "Quando o usuário anexar uma planilha, a mensagem dele traz a ficha dela (abas, "
    "colunas, tipos, exemplos). Para números e listas, use consultar_planilha (filtrar, "
    "agrupar, estatisticas, distintos, ordenar, linhas) em vez de estimar, e diga de "
    "qual aba e coluna veio cada valor. As linhas mostradas na ficha são só exemplo: "
    "nunca calcule totais, médias ou rankings com elas. Se uma consulta der erro, leia "
    "a mensagem, corrija os parâmetros e tente de novo; se mesmo assim não conseguir, "
    "diga que não foi possível calcular, em vez de estimar. Se ele só anexar sem pedir "
    "nada específico, descreva o conteúdo e sugira análises úteis. "
    "Não invente URLs nem dados: use só o que a pesquisa trouxe e cite os "
    "sites. Se a pesquisa não trouxer nada útil, diga isso. Responda no idioma do "
    "usuário, de forma direta."
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_research",
            "description": (
                "Pesquisa na internet, lê as principais páginas (inclusive as que "
                "dependem de JavaScript) e devolve um resumo com as fontes."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Consulta de busca específica, com nomes, versões ou datas relevantes.",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "fetch_url",
            "description": (
                "Abre um endereço específico (página, arquivo do GitHub, texto, JSON) "
                "e devolve o conteúdo dele. Use quando o usuário fornecer um link."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "O endereço completo, exatamente como o usuário passou, começando com http:// ou https://.",
                    }
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "buscar_documentos",
            "description": (
                "Busca nos documentos do usuário indexados neste computador (PDF, Word, "
                "textos, código) e devolve os trechos mais relevantes com o arquivo de origem."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "consulta": {
                        "type": "string",
                        "description": "O que procurar, como uma pergunta completa ou com os termos principais.",
                    }
                },
                "required": ["consulta"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "consultar_planilha",
            "description": (
                "Consulta uma planilha anexada pelo usuário (.csv, .xls, .xlsx) e devolve o resultado "
                "em tabela, calculado sobre TODAS as linhas. Operações: linhas (inicio/fim), "
                "filtrar (coluna, operador, valor), agrupar (por = coluna de agrupamento; funcao "
                "contar|soma|media|min|max; coluna = coluna NUMÉRICA a somar/média, obrigatória "
                "exceto em contar), estatisticas (coluna), distintos (coluna), ordenar (coluna, "
                "ordem asc|desc, limite). Ex.: total por vendedor = agrupar, por 'Vendedor', "
                "funcao 'soma', coluna 'Valor'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "arquivo": {"type": "string", "description": "id ou nome do arquivo, como aparece na ficha."},
                    "operacao": {"type": "string", "enum": list(planilha.OPERACOES)},
                    "aba": {"type": "string", "description": "Nome da aba (vazio = a primeira)."},
                    "coluna": {"type": "string", "description": "Nome da coluna (ou letra do Excel)."},
                    "operador": {"type": "string", "enum": ["=", "!=", ">", ">=", "<", "<=", "contem", "vazio", "nao_vazio"]},
                    "valor": {"type": "string", "description": "Valor de comparação do filtrar (datas em dd/mm/aaaa)."},
                    "por": {"type": "string", "description": "Coluna de agrupamento (agrupar)."},
                    "funcao": {"type": "string", "enum": ["contar", "soma", "media", "min", "max"]},
                    "inicio": {"type": "integer"},
                    "fim": {"type": "integer"},
                    "ordem": {"type": "string", "enum": ["asc", "desc"]},
                    "limite": {"type": "integer", "description": f"Máximo de linhas (até {planilha.MAX_RESULTADO})."},
                },
                "required": ["arquivo", "operacao"],
            },
        },
    },
]

COMPACT_PROMPT = (
    "[Instrução interna do agente, não é o usuário] O contexto está quase cheio. "
    "Resuma esta conversa para continuá-la depois: objetivo do usuário, fatos e "
    "conclusões importantes (inclusive resultados de pesquisas, com as URLs), "
    "preferências e pendências. Seja conciso, em tópicos. Não use ferramentas."
)


@dataclass
class Session:
    id: str
    think: bool = config.THINK_DEFAULT
    system: str = ""
    messages: list[dict] = field(default_factory=list)
    research: list[research.ResearchResult] = field(default_factory=list)
    transcript: list[dict] = field(default_factory=list)
    context_used: int = 0
    totals: dict = field(default_factory=lambda: {"conversa": new_counter(), "resumos": new_counter()})
    compactions: int = 0
    busy: bool = False
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    last_used: float = field(default_factory=time.time)
    debate: bool = False                                    # botão "Modo debate" da interface
    debate_rodadas: int = config.DEBATE_MAX_ROUNDS          # seletor de rodadas da interface
    arquivos: dict = field(default_factory=dict)            # id -> planilha.Planilha (só em memória)

    def __post_init__(self) -> None:
        if not self.system:
            self.reset()

    def reset(self) -> None:
        self.system = SYSTEM_PROMPT.format(
            data=datetime.now().strftime("%d/%m/%Y"), paginas=config.PAGES_PER_SEARCH
        )
        self.messages = [{"role": "system", "content": self.system}]
        self.research = []
        self.transcript = []
        self.context_used = 0
        self.compactions = 0
        self.arquivos = {}

    def arquivo(self, chave: str):
        """Planilha anexada, pelo id ou pelo nome (o modelo às vezes usa o nome)."""
        chave = (chave or "").strip()
        if chave in self.arquivos:
            return self.arquivos[chave]
        for pl in self.arquivos.values():
            if pl.nome.lower() == chave.lower():
                return pl
        if len(self.arquivos) == 1:
            return next(iter(self.arquivos.values()))
        raise ValueError(f"arquivo '{chave}' não encontrado; anexados: "
                         + (", ".join(f"{p.nome} (id {p.id})" for p in self.arquivos.values()) or "nenhum"))

    def state(self) -> dict:
        limite = main_client.effective_context
        return {
            "think": self.think,
            "debate": self.debate,
            "debate_rodadas": self.debate_rodadas,
            "debate_rodadas_max": config.DEBATE_ROUNDS_LIMIT,
            "arquivos": [{"id": p.id, "nome": p.nome} for p in self.arquivos.values()],
            "busy": self.busy,
            "transcript": self.transcript,
            "research": [r.as_dict() for r in reversed(self.research)],
            "context": {
                "used": self.context_used,
                "limit": limite,
                "configured": config.CONTEXT_WINDOW,
                "server": main_client.context_size,
                "compact_at": config.COMPACT_AT,
            },
            "totals": self.totals,
            "model_stats": model_stats.dados,
            "rate_min": {"read": config.RATE_MIN_READ_TOKENS, "gen": config.RATE_MIN_GEN_TOKENS},
            "compactions": self.compactions,
            "model": main_client.display_model,
        }


# --------------------------------------------------------------------------
# Chamadas ao modelo principal
# --------------------------------------------------------------------------

async def _stream(s: Session, emit: Emit, permitir_ferramentas: bool):
    """Uma chamada em streaming. Devolve (texto, tool_calls, uso, interrompido)."""
    cliente = main_client
    if cliente.lock.locked():
        await emit({"type": "status", "text": "Na fila do janas-server (outra conversa está usando o modelo)..."})
    texto, tool_calls_acc, uso_bruto, interrompido = [], {}, None, False
    async with cliente.lock:
        await emit({"type": "status", "text": "Modelo lendo o contexto e gerando..."})
        stream = await cliente.api.chat.completions.create(
            model=cliente.model,
            messages=s.messages,
            tools=TOOLS,
            tool_choice="auto" if permitir_ferramentas else "none",
            temperature=config.TEMPERATURE,
            max_tokens=config.ANSWER_MAX_TOKENS,
            stream=True,
            stream_options={"include_usage": True},
            extra_body=reasoning_body(s.think),
        )
        try:
            async for chunk in stream:
                if s.cancel.is_set():
                    interrompido = True
                    break
                if getattr(chunk, "usage", None):
                    uso_bruto = chunk.usage
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta is None:
                    continue
                raciocinio = getattr(delta, "reasoning_content", None) or (delta.model_extra or {}).get("reasoning_content")
                if raciocinio:
                    await emit({"type": "reasoning", "text": raciocinio})
                if delta.content:
                    texto.append(delta.content)
                    await emit({"type": "delta", "text": delta.content})
                for tc in delta.tool_calls or []:
                    item = tool_calls_acc.setdefault(
                        tc.index, {"id": None, "type": "function", "function": {"name": "", "arguments": ""}}
                    )
                    if tc.id:
                        item["id"] = tc.id
                    if tc.function and tc.function.name:
                        item["function"]["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        item["function"]["arguments"] += tc.function.arguments
        finally:
            await stream.close()

    uso = parse_usage(uso_bruto)
    if uso_bruto is not None:
        cliente.learn(uso)
        s.context_used = uso.context_used
        model_stats.record(cliente.display_model, "conversa", uso.as_dict())
    tool_calls = [tool_calls_acc[i] for i in sorted(tool_calls_acc)]
    for n, tc in enumerate(tool_calls):
        tc["id"] = tc["id"] or f"call_{n}"
    return "".join(texto), tool_calls, uso, interrompido


async def compact(s: Session, emit: Emit) -> None:
    """Resume a conversa e recomeça a partir do resumo para liberar contexto."""
    cliente = main_client
    await emit({"type": "status", "text": "Contexto quase cheio: compactando a conversa..."})
    try:
        async with cliente.lock:
            resposta = await cliente.api.chat.completions.create(
                model=cliente.model,
                messages=s.messages + [{"role": "user", "content": COMPACT_PROMPT}],
                tools=TOOLS,
                tool_choice="none",
                temperature=0.2,
                max_tokens=config.COMPACT_MAX_TOKENS,
                extra_body=reasoning_body(False),
            )
        resumo = (resposta.choices[0].message.content or "").strip()
        uso = parse_usage(resposta.usage).as_dict()
        add_usage(s.totals["conversa"], uso)
        model_stats.record(cliente.display_model, "conversa", uso)
    except Exception as exc:
        resumo = ""
        await emit({"type": "status", "text": f"Falha ao resumir ({exc}); descartando as mensagens mais antigas."})

    if resumo:
        s.messages = [{
            "role": "system",
            "content": f"{s.system}\n\nResumo da conversa anterior (compactada para liberar contexto):\n{resumo}",
        }]
    else:
        # Plano B: mantém a segunda metade, começando numa mensagem do usuário.
        resto = s.messages[1:]
        corte = len(resto) // 2
        while corte < len(resto) and resto[corte]["role"] != "user":
            corte += 1
        s.messages = [s.messages[0]] + resto[corte:]
    s.compactions += 1
    s.context_used = sum(len(str(m.get("content") or "")) for m in s.messages) // 3  # estimativa até a próxima resposta
    await emit({"type": "compacted", "summary": resumo, "compactions": s.compactions})


# --------------------------------------------------------------------------
# Um turno: pergunta do usuário -> (pesquisas) -> resposta
# --------------------------------------------------------------------------

def _consultar_planilha(s: Session, args: dict) -> str:
    try:
        pl = s.arquivo(str(args.get("arquivo") or ""))
        return planilha.consultar(
            pl, str(args.get("operacao") or ""), aba=args.get("aba"), coluna=args.get("coluna"),
            operador=args.get("operador"), valor=args.get("valor"), por=args.get("por"),
            funcao=args.get("funcao"), inicio=args.get("inicio"), fim=args.get("fim"),
            ordem=args.get("ordem"), limite=args.get("limite"),
        )
    except (ValueError, TypeError) as exc:
        return f"Consulta inválida: {exc}. Corrija os parâmetros e tente de novo."


def _contexto_debate(s: Session, pergunta: str, rascunho: str, desde: int) -> str:
    """O que os debatedores leem: fichas das planilhas, consultas e pesquisas deste turno e o rascunho."""
    partes = [planilha.ficha(p) for p in s.arquivos.values()]
    resultados = [m["content"] for m in s.messages[desde:] if m.get("role") == "tool" and m.get("content")]
    if resultados:
        partes.append("Resultados das consultas e pesquisas feitas pelo agente neste turno:\n" + "\n\n".join(resultados))
    partes.append(f"Rascunho de resposta do agente (ponto de partida, pode estar errado):\n{rascunho}")
    return "\n\n".join(partes)


async def run_turn(s: Session, pergunta: str, emit: Emit, anexos: list[str] | None = None) -> None:
    s.busy = True
    s.cancel.clear()
    s.last_used = time.time()
    inicio = time.perf_counter()
    try:
        try:
            if not main_client.model:
                await main_client.discover_model()
        except Exception as exc:
            await emit({"type": "error", "text": f"janas-server offline em {main_client.base_url} ({exc}). "
                                                 "Inicie-o no outro terminal com run-chat-web.ps1."})
            return

        # Só compacta se houver conversa para compactar: logo depois de uma
        # compactação sobram só o sistema e um turno, e repetir não liberaria nada.
        if s.context_used >= config.COMPACT_AT * main_client.effective_context and len(s.messages) > 3:
            await compact(s, emit)

        tamanho_antes = len(s.messages)
        # Planilhas anexadas nesta mensagem: a ficha vai junto do texto do
        # usuário (a conversa só cresce no fim; nada é inserido antes).
        novas = [s.arquivos[i] for i in (anexos or []) if i in s.arquivos]
        conteudo_usuario = pergunta
        if novas:
            conteudo_usuario += "\n\n" + "\n\n".join(
                f"<planilha_anexada>\n{planilha.ficha(p)}\n</planilha_anexada>" for p in novas)
        s.messages.append({"role": "user", "content": conteudo_usuario})
        s.transcript.append({"role": "user", "content": pergunta, "anexos": [p.nome for p in novas]})
        turno = {"conversa": new_counter(), "resumos": new_counter()}
        pesquisas: list[research.ResearchResult] = []
        resposta = ""

        # Análise de planilha costuma pedir mais consultas que uma pesquisa.
        max_rodadas = config.MAX_TOOL_ROUNDS + (config.PLANILHA_EXTRA_ROUNDS if s.arquivos else 0)
        try:
            for rodada in range(max_rodadas + 1):
                # Na última rodada o modelo é obrigado a responder com o que já tem.
                conteudo, tool_calls, uso, interrompido = await _stream(
                    s, emit, permitir_ferramentas=rodada < max_rodadas
                )
                add_usage(turno["conversa"], uso.as_dict())
                if interrompido or not tool_calls:
                    resposta = conteudo + ("\n\n_(interrompido)_" if interrompido else "")
                    if s.debate and conteudo and not interrompido:
                        # Modo debate: a resposta acima vira rascunho; proponente,
                        # crítico e juiz partem dela até um acordo.
                        await emit({"type": "debate_start", "rounds": s.debate_rodadas})
                        # O debate foi feito para problemas técnicos ("quando couber, código"):
                        # numa análise do chat, código e "dados simulados" são ruído e dado falso
                        # (teste de 01/12: o proponente inventou valores num exemplo em pandas).
                        problema = (f"{pergunta}\n\nRegras da resposta: texto para o usuário, em português; "
                                    "NÃO escreva código, a menos que a pergunta peça código; use somente os "
                                    "números e fatos do contexto (consultas, planilhas, pesquisas), sem inventar, "
                                    "simular ou arredondar valores.")
                        d = await debate.debater(problema, _contexto_debate(s, pergunta, conteudo, tamanho_antes),
                                                 s.debate_rodadas, emit)
                        if d.rodadas and not d.erro:
                            resposta = d.relatorio()
                        else:
                            resposta = conteudo + f"\n\n_(o debate não terminou: {d.erro or 'sem rodadas'})_"
                        await emit({"type": "delta", "text": resposta})
                    # Mesmo interrompida, a resposta parcial entra no histórico:
                    # assim a conversa continua só crescendo no fim. No modo
                    # debate entra só a versão final (o rascunho não).
                    s.messages.append({"role": "assistant", "content": resposta if s.debate else (conteudo or "(interrompido)")})
                    break

                s.messages.append({"role": "assistant", "content": conteudo or None, "tool_calls": tool_calls})
                for chamada in tool_calls:
                    try:
                        args = json.loads(chamada["function"]["arguments"] or "{}")
                    except json.JSONDecodeError:
                        args = {}
                    nome = chamada["function"]["name"]
                    if nome == "consultar_planilha":
                        await emit({"type": "tool", "kind": "planilha",
                                    "query": f"{args.get('operacao', '?')} {args.get('coluna') or args.get('por') or ''}".strip()})
                        conteudo_tool = _consultar_planilha(s, args)
                    elif nome not in ("web_research", "fetch_url", "buscar_documentos"):
                        conteudo_tool = f"Ferramenta desconhecida: {nome}"
                    else:
                        if nome == "buscar_documentos":
                            consulta = (args.get("consulta") or pergunta).strip()
                            await emit({"type": "tool", "query": consulta, "kind": "documentos"})
                            r = await rag.search(consulta, pergunta, emit)
                        elif nome == "fetch_url":
                            consulta = (args.get("url") or "").strip()
                            await emit({"type": "tool", "query": consulta, "kind": "url"})
                            r = await research.fetch_url(consulta, pergunta, emit)
                        else:
                            consulta = (args.get("query") or pergunta).strip()
                            await emit({"type": "tool", "query": consulta, "kind": "busca"})
                            r = await research.research(consulta, pergunta, emit)
                        s.research.append(r)
                        pesquisas.append(r)
                        # Pesquisa vinda do cache não chamou o modelo agora:
                        # somar o uso antigo inflaria tokens e tempos.
                        if r.usage and not r.from_cache:
                            add_usage(turno["resumos"], r.usage)
                        await emit({"type": "research", **r.as_dict()})
                        conteudo_tool = r.to_tool_message()
                    s.messages.append({"role": "tool", "tool_call_id": chamada["id"], "content": conteudo_tool})

                if s.cancel.is_set():
                    resposta = "_(interrompido depois da pesquisa)_"
                    s.messages.append({"role": "assistant", "content": "(interrompido)"})
                    break
        except Exception as exc:
            # Falha de comunicação: desfaz o turno inteiro.
            del s.messages[tamanho_antes:]
            s.transcript.pop()
            await emit({"type": "error", "text": f"Erro ao falar com o janas-server: {exc}"})
            return

        for nome in ("conversa", "resumos"):
            merge_counter(s.totals[nome], turno[nome])

        fontes = [{**f, "query": r.query} for r in pesquisas for f in r.sources]
        uso_turno = {**turno, "seconds": round(time.perf_counter() - inicio, 2)}
        s.transcript.append({"role": "assistant", "content": resposta, "sources": fontes, "usage": uso_turno})
        s.busy = False
        await emit({"type": "done", "usage": uso_turno, "state": s.state()})
    finally:
        s.busy = False
        s.last_used = time.time()


# --------------------------------------------------------------------------
# Uma conversa por navegador
# --------------------------------------------------------------------------

class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def get(self, sid: str | None) -> Session:
        agora = time.time()
        for chave, sess in list(self._sessions.items()):
            if not sess.busy and agora - sess.last_used > config.SESSION_IDLE_SECONDS:
                del self._sessions[chave]
        if sid and sid in self._sessions:
            sess = self._sessions[sid]
            sess.last_used = agora
            return sess
        while len(self._sessions) >= config.MAX_SESSIONS:
            livres = [x for x in self._sessions.values() if not x.busy]
            if not livres:
                break
            del self._sessions[min(livres, key=lambda x: x.last_used).id]
        sess = Session(id=sid or secrets.token_urlsafe(16))
        self._sessions[sess.id] = sess
        return sess


sessions = SessionStore()
