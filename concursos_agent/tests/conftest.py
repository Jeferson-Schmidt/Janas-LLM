"""Mundo simulado: listagem, textos das notícias, modelo e Telegram falsos."""

from __future__ import annotations

import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src import settings  # noqa: E402
from src.llm import ServidorFora  # noqa: E402
from src.notify import EntregaFalhou  # noqa: E402
from src.pipeline import Dependencias, executar  # noqa: E402
from src.rules import TZ  # noqa: E402
from src.sources import Anuncio  # noqa: E402
from src.store import Store  # noqa: E402


def texto_edital(orgao: str, fim: date | None, salario: str = "10.000,00", numero: str = "01/2026",
                 inicio: date | None = None, hora: str = "", cargos: list[dict] | None = None,
                 falhar: bool = False, total: int | None = None, provas: str = "") -> str:
    """
    Notícia simulada. O modelo falso lê dela o que um modelo bem-comportado
    extrairia; 'cargos' (JSON num marcador) substitui o cargo padrão e
    'falhar' simula a resposta cortada no limite de tokens.
    """
    periodo = (f"As inscrições vão de {inicio:%d/%m/%Y} a {fim:%d/%m/%Y}" if inicio and fim
               else f"As inscrições vão até {fim:%d/%m/%Y}" if fim else "As inscrições serão divulgadas")
    texto = (f"{orgao} publica o Edital nº {numero}. {periodo}{(' às ' + hora) if hora else ''}. "
             f"Cargo de Analista com remuneração de R$ {salario}. Banca: Instituto Teste.")
    if cargos is not None:
        for c in cargos:  # o salário precisa estar escrito no texto para passar na validação
            if c.get("salario"):
                valor = f"{c['salario']:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
                texto += f" {c['nome']}: R$ {valor}."
        texto += " ##CARGOS##" + json.dumps(cargos, ensure_ascii=False) + "##FIM##"
    if falhar:
        texto += " ##FALHAR##"
    if total is not None:
        texto += f" ##TOTAL##{total}##"
    if provas:
        texto += f" Provas em {provas}."
    return texto


class FakeLLM:
    """Lê do próprio texto o que um modelo bem-comportado extrairia."""

    def __init__(self, fora: bool = False) -> None:
        self.fora = fora
        self.chamadas = 0
        self.tokens = {"chamadas": 0}

    def health(self) -> str:
        if self.fora:
            raise ServidorFora("simulado: servidor fora")
        return "modelo-falso"

    def json(self, sistema, usuario, schema, max_tokens=1500, max_tokens_retry=4000):
        self.chamadas += 1
        self.tokens["chamadas"] += 1
        self.ultimo_prompt = usuario
        t = usuario
        if "##FALHAR##" in t:
            return None, '{"orgao": "x", "cargos": [{"nome": "Médico", "sal', "length"
        marcados = re.search(r"##CARGOS##(.*?)##FIM##", t)
        datas = re.findall(r"(\d{2})/(\d{2})/(\d{4})", t)
        iso = [f"{a}-{m}-{d}" for d, m, a in datas]
        fim = iso[-1] if iso else None
        inicio = iso[-2] if len(iso) >= 2 else None
        hora = re.search(r" às (\d{2}:\d{2})", t)
        sal = re.search(r"R\$ ([\d.]+,\d{2})", t)
        num = re.search(r"Edital nº (\S+)\.", t)
        orgao = re.search(r"<texto>\s*(.*?) publica o Edital", t, re.DOTALL)
        trecho_provas = re.search(r"Provas em ([^.]*)\.", t)
        ufs_provas = re.findall(r"\(([A-Z]{2})\)", trecho_provas.group(1)) if trecho_provas else []
        ufs_provas += getattr(self, "ufs_provas_extra", [])
        return {
            "orgao": orgao.group(1).strip() if orgao else "x", "uf": None, "banca": "Instituto Teste",
            "numero_edital": num.group(1) if num else None, "ano": int(fim[:4]) if fim else None,
            "prazo_inicio": inicio, "prazo_fim": fim, "prazo_fim_hora": hora.group(1) if hora else None,
            "ufs_provas": ufs_provas,
            "cargos_total": (int(re.search(r"##TOTAL##(\d+)##", t).group(1)) if "##TOTAL##" in t
                             else len(json.loads(marcados.group(1))) if marcados else 1),
            "cargos": json.loads(marcados.group(1)) if marcados else [
                {"nome": "Analista", "vagas": 2, "cadastro_reserva": False,
                 "salario": float(sal.group(1).replace(".", "").replace(",", ".")) if sal else None,
                 "escolaridade": "Superior"}],
        }, "", "stop"


class Mundo:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.anuncios: list[Anuncio] = []
        self.textos: dict[str, str] = {}
        self.enviadas: list[list[str]] = []
        self.lidos: list[str] = []
        self.falhar_entrega = False
        self.llm = FakeLLM()
        self.momento = datetime(2026, 12, 10, 3, 0, tzinfo=TZ)
        self.store = Store(tmp / "t.db")
        self.cfg = settings.normalize_config({})

    def anunciar(self, url: str, orgao: str, uf: str, fim: date | None, salario_max: float | None = 10000.0,
                 situacao: str = "aberto", titulo: str = "", **texto_kw) -> None:
        self.anuncios = [a for a in self.anuncios if a.url != url]
        self.anuncios.append(Anuncio(fonte="pci", url=url, orgao=orgao, uf=uf, prazo_fim=fim, titulo=titulo,
                                     salario_max=salario_max, situacao=situacao, niveis=["Superior"]))
        self.textos[url] = texto_edital(orgao, fim if situacao == "aberto" else texto_kw.pop("fim_texto", fim),
                                        **texto_kw)

    def entregar(self, mensagens: list[str]) -> None:
        if self.falhar_entrega:
            raise EntregaFalhou("simulado: Telegram fora")
        self.enviadas.append(mensagens)

    def rodar(self, **kw) -> dict:
        deps = self.deps()
        return executar(self.cfg, self.store, deps, self.tmp / "listas", log=lambda m: None,
                        pasta_falhas=self.tmp / "falhas", **kw)

    def deps(self) -> Dependencias:
        def texto(anuncio):
            self.lidos.append(anuncio.url)
            return self.textos[anuncio.url]

        return Dependencias(buscar_anuncios=lambda: [Anuncio(**vars(a)) for a in self.anuncios],
                            buscar_texto=texto, llm=self.llm, entregar=self.entregar, agora=lambda: self.momento)

    def anunciar_fonte(self, anuncio: Anuncio, texto: str) -> None:
        """Anúncio de qualquer fonte (banca, DOU), com o texto da página."""
        self.anuncios = [a for a in self.anuncios if a.url != anuncio.url]
        self.anuncios.append(anuncio)
        self.textos[anuncio.url] = texto

    def ultima(self) -> str:
        return "\n".join(self.enviadas[-1]) if self.enviadas else ""

    def status(self) -> dict:
        return {r["orgao"]: r["status"] for r in self.store.listar()}


@pytest.fixture
def mundo(tmp_path):
    m = Mundo(tmp_path)
    yield m
    m.store.close()
