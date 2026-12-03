"""
Avaliação de cada item pelo modelo local: notas e resumo em português.

Uma conversa curta por item (título + resumo da fonte, ~300-800 tokens):
~10 s no 35B. O modelo julga relevância para os temas do usuário e grau de
novidade, e resume SÓ com o que está no texto (o abstract não é o artigo
inteiro, e ele não deve completar com o que imagina).
"""

from __future__ import annotations

from dataclasses import dataclass

from .sources import Item

SISTEMA = (
    "Você é um curador de pesquisa em inteligência artificial. Recebe um artigo, post de laboratório "
    "ou notícia (título e resumo) e os temas de interesse do usuário. Avalie com rigor:\n"
    "- relevancia (0-10): quanto interessa a quem acompanha esses temas; fora dos temas = baixa.\n"
    "- inovacao (0-10): quão nova e significativa é a contribuição (método novo, resultado forte, "
    "modelo/lançamento importante = alta; aplicação incremental, survey genérico, opinião = baixa).\n"
    "- resumo: 2 a 3 frases em português do Brasil, só com o que está no texto fornecido; não invente "
    "números nem detalhes que não aparecem.\n"
    "- por_que_importa: 1 frase em português sobre o impacto prático para quem acompanha os temas.\n"
    "Seja exigente: a maioria dos itens deve ficar abaixo de 7."
)

TIPOS_CONTRIBUICAO = ["método novo", "modelo ou lançamento", "benchmark ou avaliação", "resultado empírico",
                      "survey ou revisão", "ferramenta ou sistema", "aplicação", "notícia ou opinião"]

SCHEMA = {
    "type": "object",
    "properties": {
        "tema": {"type": "string"},
        "relevancia": {"type": "integer", "minimum": 0, "maximum": 10},
        "inovacao": {"type": "integer", "minimum": 0, "maximum": 10},
        "contribuicao": {"type": "string", "enum": TIPOS_CONTRIBUICAO},
        "resumo": {"type": "string"},
        "por_que_importa": {"type": "string"},
    },
    "required": ["tema", "relevancia", "inovacao", "contribuicao", "resumo", "por_que_importa"],
    "additionalProperties": False,
}


@dataclass
class Avaliacao:
    tema: str
    relevancia: int
    inovacao: int
    contribuicao: str
    resumo: str
    por_que_importa: str
    nota: float
    falhou: bool = False


def prompt(item: Item, temas: dict[str, str]) -> str:
    lista = "\n".join(f"- {nome}: {desc.split('palavras')[0].strip(' .;')}" for nome, desc in temas.items())
    origem = {"artigo": "artigo científico (preprint)", "publicado": "artigo publicado",
              "laboratorio": "post de laboratório de IA", "noticia": "notícia"}.get(item.tipo, item.tipo)
    extras = []
    if item.sinais.get("veiculo"):
        extras.append(f"publicado em: {item.sinais['veiculo']}")
    if item.sinais.get("votos_hf"):
        extras.append(f"votos no Hugging Face Daily Papers: {item.sinais['votos_hf']}")
    return (f"Temas de interesse do usuário:\n{lista}\n\n"
            f"Tipo: {origem}. Fonte: {item.fonte}." + (f" ({'; '.join(extras)})" if extras else "") + "\n"
            f"Título: {item.titulo}\n<resumo_da_fonte>\n{item.resumo[:3500] or '(sem resumo)'}\n</resumo_da_fonte>\n\n"
            f"Em 'tema', use um dos nomes da lista ou 'outro'. Responda no JSON pedido.")


def nota_final(relevancia: int, inovacao: int, item: Item) -> float:
    """Média das duas notas; um empurrão pequeno para o que a comunidade votou muito."""
    nota = 0.55 * relevancia + 0.45 * inovacao
    if (item.sinais.get("votos_hf") or 0) >= 30:
        nota += 0.3
    return round(min(10.0, nota), 2)


def avaliar(llm, item: Item, temas: dict[str, str]) -> Avaliacao:
    bruto, motivo = llm.json(SISTEMA, prompt(item, temas), SCHEMA)
    if bruto is None:
        return Avaliacao("", 0, 0, "", "", f"(avaliação falhou: {motivo or 'JSON inválido'})", 0.0, falhou=True)

    def inteiro(chave: str) -> int:
        try:
            return max(0, min(10, int(bruto.get(chave) or 0)))
        except (TypeError, ValueError):
            return 0

    rel, inov = inteiro("relevancia"), inteiro("inovacao")
    tema = str(bruto.get("tema") or "").strip()
    if tema not in temas:
        tema = "outro"
    return Avaliacao(tema=tema, relevancia=rel, inovacao=inov,
                     contribuicao=str(bruto.get("contribuicao") or ""),
                     resumo=str(bruto.get("resumo") or "").strip(),
                     por_que_importa=str(bruto.get("por_que_importa") or "").strip(),
                     nota=nota_final(rel, inov, item))
