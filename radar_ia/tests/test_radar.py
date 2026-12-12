"""Testes do Radar de IA: leitores das fontes, junção, pré-nota, avaliação e fluxo (modelo e rede simulados)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import coleta, ranking, robots, settings  # noqa: E402
from src.avaliar import avaliar, nota_final  # noqa: E402
from src.pipeline import TZ, Dependencias, executar  # noqa: E402
from src.sources import Item, arxiv, hf_papers, laboratorios, ler_feed, openalex  # noqa: E402
from src.store import Store  # noqa: E402

ARXIV_RSS = b"""<?xml version="1.0"?><rss xmlns:dc="http://purl.org/dc/elements/1.1/" version="2.0"><channel>
<item><title>Speculative Decoding for Small Language Models</title><link>https://arxiv.org/abs/2612.00001</link>
<description>arXiv:2612.00001v1 Announce Type: new  Abstract: We propose a quantization-aware speculative decoding method for efficient inference.</description>
<category>cs.CL</category><category>cs.LG</category><dc:creator>A. Silva, B. Souza</dc:creator></item>
<item><title>Old Paper Revised</title><link>https://arxiv.org/abs/2501.00002</link>
<description>arXiv:2501.00002v3 Announce Type: replace  Abstract: Revised version.</description></item>
</channel></rss>"""


def test_arxiv_rss():
    itens = arxiv.parse(ARXIV_RSS)
    assert len(itens) == 1  # "replace" (versão nova de artigo antigo) fica de fora
    it = itens[0]
    assert it.arxiv_id == "2612.00001" and it.url == "https://arxiv.org/abs/2612.00001"
    assert it.resumo.startswith("We propose") and it.categorias == ["cs.CL", "cs.LG"] and "Silva" in it.autores


def test_feed_com_descricao_sem_filhos():
    """Regressão: Element sem filhos é falso; a descrição não pode se perder num 'or'."""
    rss = b"<rss><channel><item><title>T</title><link>https://x.org/a</link><description>texto</description>" \
          b"<pubDate>Wed, 02 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"
    (it,) = ler_feed(rss, "Blog", "laboratorio")
    assert it.resumo == "texto" and it.data.year == 2026


def test_atom():
    atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Post</title>
    <link rel="alternate" href="https://lab.org/post"/><summary>Resumo</summary><updated>2026-12-02T10:00:00Z</updated></entry></feed>"""
    (it,) = ler_feed(atom, "Lab", "laboratorio")
    assert it.url == "https://lab.org/post" and it.resumo == "Resumo"


def test_hf_e_juncao_com_arxiv():
    hf = json.dumps([{"paper": {"id": "2612.00001", "title": "Speculative Decoding for Small Language Models",
                                "summary": "Resumo HF", "upvotes": 42, "authors": [{"name": "A. Silva"}]}}]).encode()
    itens = coleta.juntar(arxiv.parse(ARXIV_RSS) + hf_papers.parse(hf))
    assert len(itens) == 1 and itens[0].fonte == "arxiv" and itens[0].sinais["votos_hf"] == 42


def test_openalex_veiculos_e_abstract():
    dados = {"results": [
        {"title": "A", "doi": "https://doi.org/10.1/a", "abstract_inverted_index": {"world": [1], "hello": [0]},
         "primary_location": {"source": {"display_name": "Nature Communications"}}},
        {"title": "B", "primary_location": {"source": {"display_name": "Journal of Computer Science Education"}}},
        {"title": "C", "primary_location": {"source": {"display_name": "Artificial Intelligence Review"}}},
        {"title": "D", "primary_location": {"source": {"display_name": "Artificial Intelligence"}}},
    ]}
    itens = openalex.parse(json.dumps(dados).encode(), settings.DEFAULTS["veiculos_confiaveis"])
    assert [i.titulo for i in itens] == ["A", "D"]  # "Science" não pega "Computer Science"; "=Artificial Intelligence" é exato
    assert itens[0].resumo == "hello world" and itens[0].doi == "10.1/a"


def test_anthropic_e_meta():
    pagina = ('<a href="/news/announcements">Announcements</a><a href="/news/claude-new-model">Introducing a new model '
              'with better reasoning</a><a href="/news/x">ok</a>')
    (it,) = laboratorios.parse_anthropic(pagina)
    assert it.url == "https://www.anthropic.com/news/claude-new-model" and it.sem_data
    links = laboratorios.links_meta('<a href="/blog/">Blog</a><a href="https://ai.meta.com/blog/llama-x/">x</a><a href="/blog/llama-x">y</a>')
    assert links == ["https://ai.meta.com/blog/llama-x/"]
    m = laboratorios.meta_da_pagina('<meta property="og:title" content="Llama X"><meta property="og:description" content="Desc">',
                                    links[0])
    assert (m.titulo, m.resumo) == ("Llama X", "Desc")


def test_robots_arxiv_api_proibida():
    r = robots.interpretar("User-agent: *\nDisallow: /\n", settings.USER_AGENT)
    assert not r.permite("/api/query")


# --------------------------------------------------------------- pré-nota

def _item(titulo, resumo="", tipo="artigo", **sinais):
    return Item(fonte="arxiv", tipo=tipo, titulo=titulo, url="https://x/" + titulo, resumo=resumo, sinais=dict(sinais))


def test_pre_nota_por_palavras_e_votos():
    itens = [_item("Quantization of mixture of experts for efficient inference"),
             _item("A study of protein folding"),
             _item("Retrieval-augmented generation with dense retrieval", votos_hf=80)]
    ranking.pre_notas(itens, settings.DEFAULTS["temas"], llm=None)
    notas = [i.sinais["pre_nota"] for i in itens]
    assert notas[1] < notas[0] and notas[1] < notas[2]
    assert itens[0].sinais["tema_provavel"] == "Modelos locais e eficiência"


def test_escolher_respeita_cotas():
    itens = [_item(f"a{i}") for i in range(5)] + [_item("n", tipo="noticia")]
    for k, it in enumerate(itens):
        it.sinais["pre_nota"] = k / 10
    escolhidos = ranking.escolher(itens, {"artigo": 2, "noticia": 1, "publicado": 0, "laboratorio": 0})
    assert [i.titulo for i in escolhidos] == ["a4", "a3", "n"]


# ------------------------------------------------------------- avaliação

class FakeLLM:
    def __init__(self, notas=None, falhar=False):
        self.notas = notas or {}
        self.falhar = falhar
        self.tem_embeddings = False
        self.tokens = {}
        self.chamadas = 0

    def health(self):
        return "modelo-falso"

    def json(self, sistema, usuario, schema, max_tokens=700, max_tokens_retry=1500):
        self.chamadas += 1
        if self.falhar:
            return None, "length"
        titulo = usuario.split("Título: ")[1].split("\n")[0]
        rel, inov = self.notas.get(titulo, (5, 5))
        return {"tema": "LLMs e agentes", "relevancia": rel, "inovacao": inov, "contribuicao": "método novo",
                "resumo": f"Resumo de {titulo}.", "por_que_importa": "Importa."}, "stop"


def test_avaliar_e_nota():
    it = _item("X")
    av = avaliar(FakeLLM({"X": (9, 8)}), it, settings.DEFAULTS["temas"])
    assert (av.relevancia, av.inovacao, av.tema) == (9, 8, "LLMs e agentes") and av.nota == nota_final(9, 8, it)
    falha = avaliar(FakeLLM(falhar=True), it, settings.DEFAULTS["temas"])
    assert falha.falhou and falha.nota == 0


# ------------------------------------------------------------------ fluxo

class Mundo:
    def __init__(self, tmp):
        self.store = Store(tmp / "r.db")
        self.cfg = settings.normalize_config({})
        self.itens: list[Item] = []
        self.enviadas: list[list[str]] = []
        self.llm = FakeLLM()
        self.tmp = tmp

    def rodar(self, **kw):
        deps = Dependencias(buscar_itens=lambda: [Item(**vars(i)) for i in self.itens], llm=self.llm,
                            entregar=self.enviadas.append, agora=lambda: datetime(2026, 12, 3, 7, 0, tzinfo=TZ))
        return executar(self.cfg, self.store, deps, self.tmp / "listas", log=lambda m: None, **kw)


@pytest.fixture
def mundo(tmp_path):
    m = Mundo(tmp_path)
    yield m
    m.store.close()


def test_fluxo_envia_destaques_e_nao_repete(mundo):
    mundo.itens = [_item("Bom agente com ferramentas"), _item("Mediano")]
    mundo.llm.notas = {"Bom agente com ferramentas": (9, 9), "Mediano": (5, 4)}
    r = mundo.rodar()
    assert r["avaliados"] == 2 and r["destaques"] == 1
    texto = "\n".join(mundo.enviadas[0])
    assert "Bom agente com ferramentas" in texto and "Mediano" not in texto and "Por que importa" in texto
    r2 = mundo.rodar()
    assert r2["novos"] == 0 and r2["destaques"] == 0 and len(mundo.enviadas) == 1


def test_linha_de_base_para_pagina_sem_data(mundo):
    post = Item(fonte="Anthropic", tipo="laboratorio", titulo="Post antigo", url="https://a/1", sem_data=True)
    mundo.itens = [post]
    r = mundo.rodar()
    assert r["linha_base"] == 1 and r["avaliados"] == 0
    mundo.itens = [post, Item(fonte="Anthropic", tipo="laboratorio", titulo="Post novo", url="https://a/2", sem_data=True)]
    mundo.llm.notas = {"Post novo": (9, 9)}
    r = mundo.rodar()
    assert r["avaliados"] == 1 and "Post novo" in "\n".join(mundo.enviadas[-1])


def test_cota_limita_o_modelo(mundo):
    mundo.cfg["avaliar_por_tipo"] = {"artigo": 3, "publicado": 0, "laboratorio": 0, "noticia": 0}
    mundo.itens = [_item(f"Artigo {i}") for i in range(10)]
    r = mundo.rodar(enviar=False)
    assert r["novos"] == 10 and r["avaliados"] == 3 and mundo.llm.chamadas == 3


def test_falha_na_entrega_deixa_pendente(mundo):
    def falhar(_):
        raise RuntimeError("Telegram fora")

    mundo.itens = [_item("Ótimo")]
    mundo.llm.notas = {"Ótimo": (9, 9)}
    deps = Dependencias(buscar_itens=lambda: list(mundo.itens), llm=mundo.llm, entregar=falhar,
                        agora=lambda: datetime(2026, 12, 3, tzinfo=timezone.utc))
    with pytest.raises(RuntimeError):
        executar(mundo.cfg, mundo.store, deps, mundo.tmp / "listas", log=lambda m: None)
    assert mundo.store.contagem().get("avaliado") == 1  # sai na próxima execução
    r = mundo.rodar()
    assert r["destaques"] == 1 and mundo.enviadas


def test_recentes_corta_itens_antigos():
    agora = datetime.now(timezone.utc)
    itens = [Item("b", "laboratorio", "novo", "u1", data=agora - timedelta(days=1)),
             Item("b", "laboratorio", "velho", "u2", data=agora - timedelta(days=30)),
             Item("b", "laboratorio", "sem data", "u3")]
    assert [i.titulo for i in laboratorios.recentes(itens)] == ["novo", "sem data"]


def test_varios_destinatarios(monkeypatch):
    from src import notify

    assert notify.destinatarios("111, 222;333 111") == ["111", "222", "333"]
    assert notify.destinatarios("") == []

    monkeypatch.setenv("RADAR_TELEGRAM_BOT_TOKEN", "1:x")
    monkeypatch.setenv("RADAR_TELEGRAM_CHAT_ID", "111,222,333")
    chamadas = []

    def falso(c, token, chat, mensagens):
        chamadas.append(chat)
        if chat == "222":
            raise notify.EntregaFalhou("Forbidden: bot was blocked by the user")

    monkeypatch.setattr(notify, "_enviar_um", falso)
    avisos = notify.enviar_telegram(["oi"])
    assert chamadas == ["111", "222", "333"]          # um bloqueio não impede os outros
    assert len(avisos) == 1 and "222" in avisos[0]

    monkeypatch.setattr(notify, "_enviar_um", lambda *a: (_ for _ in ()).throw(notify.EntregaFalhou("x")))
    with pytest.raises(notify.EntregaFalhou):          # todos falharam: não conta como enviado
        notify.enviar_telegram(["oi"])
