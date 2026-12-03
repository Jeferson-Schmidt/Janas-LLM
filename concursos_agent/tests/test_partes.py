"""Leitor da listagem do PCI, validação literal e chave de deduplicação."""

from __future__ import annotations

from datetime import date

from src.dedupe import chave, normalizar_numero, normalizar_orgao
from src.extract import data_no_texto, hora_no_texto, valor_no_texto, validar
from src.sources import Anuncio
from src.sources.pci import parse_listagem, parse_periodo, texto_noticia

LISTAGEM = """
<div id="NACIONAL" class="ua"><div class="uf">NACIONAL</div></div>
<div class="na" data-url="x"><div class="ca"><a href="https://www.pciconcursos.com.br/noticias/ms-abre"
 title="MS abre processo">Ministério da Saúde</a>
<div class="cb"></div><div class="cc">&nbsp;</div>
<div class="cd">300 vagas até R$ 10.354,29<br><span>Vários Cargos<br><span>Superior</span></span>
</div><div class="ce"><span>14/12/2026</span></div></div></div>
<div id="SC" class="ua"><div class="uf">SANTA CATARINA</div></div>
<div class="na"><div class="ca"><a href="https://www.pciconcursos.com.br/noticias/pref-x" title="t">Prefeitura de X</a>
<div class="cc">SC</div><div class="cd">Vagas até R$ 5.130,00<br><span>Vários Cargos<br><span>Médio / Superior</span></span>
</div><div class="ce"><span>Prorrogado até<br>20/12/2026</span></div></div></div>
<div class="na"><div class="ca"><a href="https://www.pciconcursos.com.br/noticias/pref-y" title="t">Prefeitura de Y</a>
<div class="cc">SC</div><div class="cd">1 vaga até R$ 2.000,00</div><div class="ce"><span>Suspenso</span></div></div></div>
"""


def test_parse_listagem():
    a = parse_listagem(LISTAGEM)
    assert [x.orgao for x in a] == ["Ministério da Saúde", "Prefeitura de X", "Prefeitura de Y"]
    ms, x, y = a
    assert (ms.uf, ms.vagas, ms.salario_max, ms.niveis, ms.prazo_fim) == ("BR", 300, 10354.29, ["Superior"],
                                                                          date(2026, 12, 14))
    assert (x.uf, x.vagas, x.salario_max, x.situacao, x.prazo_fim) == ("SC", None, 5130.0, "prorrogado",
                                                                       date(2026, 12, 20))
    assert x.niveis == ["Médio", "Superior"]
    assert y.situacao == "suspenso" and y.prazo_fim is None


def test_parse_periodo_formatos():
    assert parse_periodo("14/12/2026") == (None, date(2026, 12, 14), "aberto")
    assert parse_periodo("12/11/2026 a 14/12/2026") == (date(2026, 11, 12), date(2026, 12, 14), "aberto")
    assert parse_periodo("12 a 14/12/2026") == (date(2026, 12, 12), date(2026, 12, 14), "aberto")
    assert parse_periodo("20/12 a 10/01/2027") == (date(2026, 12, 20), date(2027, 1, 10), "aberto")
    assert parse_periodo("Reabertura de 01/12/2026 a 15/12/2026") == (date(2026, 12, 1), date(2026, 12, 15),
                                                                      "reaberto")
    assert parse_periodo("Suspenso") == (None, None, "suspenso")


def test_texto_noticia_corta_propaganda():
    pagina = ("<html><body><div id='noticias'><h1>Órgão abre concurso</h1><p>Inscrições até 14/12/2026.</p>"
              "<p>Maximize seu potencial com apostilas</p></div></body></html>")
    t = texto_noticia(pagina)
    assert t.startswith("Órgão abre concurso") and "14/12/2026" in t and "apostila" not in t


def test_validacao_literal():
    texto = "inscrições de 12 de novembro de 2026 a 14 de dezembro de 2026, até as 14h. R$ 10.354,29 e R$ 4.740,51"
    assert data_no_texto(date(2026, 12, 14), texto) and data_no_texto(date(2026, 11, 12), texto)
    assert not data_no_texto(date(2026, 12, 15), texto)
    assert data_no_texto(date(2026, 12, 1), "até 1º de dezembro")
    assert valor_no_texto(10354.29, texto) and not valor_no_texto(9999.99, texto)
    assert hora_no_texto("14:00", texto) and not hora_no_texto("18:00", texto)


def test_validar_descarta_o_que_nao_esta_no_texto():
    a = Anuncio(fonte="pci", url="u", orgao="Órgão", uf="RS", prazo_fim=date(2026, 12, 20))
    bruto = {"prazo_fim": "2026-12-31", "prazo_inicio": None, "prazo_fim_hora": None, "banca": None,
             "numero_edital": None, "ano": None,
             "cargos": [{"nome": "Analista", "vagas": 1, "cadastro_reserva": False, "salario": 9999.0,
                         "escolaridade": None}]}
    ex = validar(bruto, a, "Inscrições até 20/12/2026. Salário de R$ 5.000,00.")
    assert ex.prazo_fim == date(2026, 12, 20) and ex.fonte_prazo == "listagem"
    assert ex.cargos[0]["salario"] is None and len(ex.avisos) == 2


def test_chave_estavel():
    c1 = chave("TRT - 4ª Região RS", "RS", 2026, "Edital nº 01/2026", [])
    c2 = chave("trt 4a regiao", "rs", 2026, "1/2026", [{"nome": "x"}])
    assert c1 == c2
    assert normalizar_orgao("Prefeitura de Joinville - SC") == "municipio joinville"
    assert normalizar_orgao("Município de Joinville") == normalizar_orgao("Prefeitura Municipal de Joinville")
    assert normalizar_orgao("PM Joinville") == "municipio joinville"
    assert normalizar_orgao("Câmara de Joinville") != normalizar_orgao("Prefeitura de Joinville")
    assert normalizar_numero("Edital nº 003/2026") == "3/2026"
    assert chave("A", "SC", 2026, None, [{"nome": "Médico"}]) != chave("A", "SC", 2026, None, [{"nome": "Enfermeiro"}])
