"""Novas fontes (bancas e DOU), robots.txt e deduplicação entre fontes."""

from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta

import httpx
import pytest

from src import robots
from src.net import Http, Proibido
from src.sources import Anuncio, dou, fepese, legalle, objetiva, salario_do_texto, uf_do_texto

HOJE = date(2026, 12, 10)
FIM = HOJE + timedelta(days=5)
AG = "concursos_agent/0.1 (uso pessoal)"


# ------------------------------------------------------------------ robots.txt

def test_robots_curingas_e_grupos():
    r = robots.interpretar("User-agent: *\nDisallow: /*.pdf\nDisallow: /*.php\nAllow: /concursos/\n", AG)
    assert r.permite("/concursos/") and r.permite("/noticias/x")
    assert not r.permite("/edital/abc.pdf") and not r.permite("/x.php?y=1")
    fcc = robots.interpretar("User-Agent: *\nDisallow: /concursos/\nDisallow: /*.pdf$\n", AG)
    assert not fcc.permite("/concursos/tre") and fcc.permite("/") and fcc.permite("/a.pdf?x=1")


def test_robots_grupo_do_agente_e_quadrix():
    quadrix = robots.interpretar("User-agent: *\nContent-Signal: search=yes\nAllow: /\n"
                                 "User-agent: ClaudeBot\nDisallow: /\n", AG)
    assert quadrix.permite("/concursos")
    proprio = robots.interpretar("User-agent: *\nAllow: /\nUser-agent: concursos_agent\nDisallow: /\n", AG)
    assert not proprio.permite("/")
    vazio = robots.interpretar("User-agent: *\nDisallow:\n", AG)
    assert vazio.permite("/qualquer")


def test_robots_por_status():
    assert robots.de_resposta(404, "", "text/html", AG).permite("/x")
    assert not robots.de_resposta(403, "", "text/html", AG).permite("/x")
    assert not robots.de_resposta(503, "", "", AG).permite("/x")
    assert not robots.de_resposta(None, "", "", AG).permite("/x")
    assert robots.de_resposta(200, "<html>app</html>", "text/html", AG).permite("/x")  # SPA no lugar do robots


def test_http_respeita_robots():
    def resposta(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /uploads/\n", headers={"content-type": "text/plain"})
        return httpx.Response(200, text="ok")

    h = Http(intervalo=1)
    h.intervalo = 0
    h.cliente = httpx.Client(transport=httpx.MockTransport(resposta))
    assert h.get_text("https://exemplo.org/concursos/") == "ok"
    with pytest.raises(Proibido):
        h.get_text("https://exemplo.org/uploads/edital.pdf")


# --------------------------------------------------------------------- bancas

LEGALLE = """
<div class="card rounded mb-4"><div class="card-body"><div class="row">
<div class="col-md-7"><p>Processo Seletivo - 003/2026</p><p>Município de Garopaba</p></div>
<div class="col-md-3"><p>Período de Inscrição</p><p><b>De:</b> 27/11/2026 <b>às</b> 00:00 <br/><b>Até:</b> 08/12/2026 <b>às</b> 18:00</p>
<a href="https://portal.editais.legalleconcursos.com.br/edital/ver/2577" title="Inscrições Abertas">Inscrições Abertas</a>
</div></div></div></div>"""


LEGALLE_ANDAMENTO = """<div class="card"><div class="card-body"><p>Concurso Público - 01/2026</p>
<p>Município de Correia Pinto</p>
<a href="https://portal.editais.legalleconcursos.com.br/edital/ver/2573" title="Mais detalhes">Mais detalhes</a></div></div>"""


def test_legalle_lista():
    (a,) = legalle.parse_lista(LEGALLE + LEGALLE_ANDAMENTO)  # o "Mais detalhes" sem período fica fora
    assert (a.orgao, a.numero, a.prazo_inicio, a.prazo_fim, a.prazo_fim_hora) == (
        "Município de Garopaba", "003/2026", date(2026, 11, 27), date(2026, 12, 8), "18:00")
    assert a.uf == "" and a.oficial


OBJETIVA = """<table><tr><td class="col-1"><a href="/informacoes/2649/"><img/></a></td>
<td><a href="/informacoes/2649/">Concurso Público TIO HUGO/RS - Município - Concurso Público 02/2026 (TESOUREIRO)</a>
Inscrições de 30/11/2026 a 22/12/2026 Inscrições Abertas!</td></tr></table>"""


def test_objetiva_lista():
    (a,) = objetiva.parse_lista(OBJETIVA)
    assert (a.orgao, a.uf, a.numero, a.prazo_fim) == ("Município de Tio Hugo", "RS", "02/2026", date(2026, 12, 22))
    assert a.url == "https://concursos.objetivas.com.br/informacoes/2649/"


def test_fepese_lista():
    pagina = ('<a href="https://2026cpvargem.fepese.org.br" class="thumb">x</a>'
              '<a href="https://2026psxaxim.fepese.org.br/">y</a><a href="https://2026psxaxim.fepese.org.br">z</a>'
              '<a href="http://fiscais.fepese.org.br/">fiscais</a>')
    lista = fepese.parse_lista(pagina)
    assert [a.url for a in lista] == ["https://2026cpvargem.fepese.org.br/", "https://2026psxaxim.fepese.org.br/"]
    assert all(a.orgao_provisorio for a in lista)


def test_uf_e_salario_do_texto():
    assert uf_do_texto("Processo Seletivo 003/2026 Município de Garopaba ... Garopaba - SC Realizar") == "SC"
    assert uf_do_texto("Concurso Público TIO HUGO/RS - Município") == "RS"
    assert uf_do_texto("Universidade Federal de Santa Catarina") == "SC"
    assert uf_do_texto("Fundação de Mato Grosso do Sul") == "MS"
    assert uf_do_texto("sem estado") == ""
    assert salario_do_texto("Merendeira Remuneração: 2.172,29 Médico Remuneração: 18.400,00 Taxa R$ 180,00") == 18400.0
    assert salario_do_texto("Tesoureiro Vide Edital R$ 180,00") is None


# ------------------------------------------------------------------------ DOU

def _xml(identifica: str, texto: str, tipo: str = "Edital", categoria: str = "Ministério da Educação/Universidade Federal de Santa Catarina") -> bytes:
    return (f'<xml><article id="1" idMateria="777" artType="{tipo}" artCategory="{categoria}" pubDate="09/12/2026" '
            f'pdfPage="http://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?data=09/12/2026&amp;pagina=50">'
            f'<body><Identifica>{identifica}</Identifica><Ementa/><Texto>&lt;p&gt;{texto}&lt;/p&gt;</Texto></body>'
            f'</article></xml>').encode()


def test_dou_filtra_abertura_de_concurso():
    abertura = dou.parse_xml(_xml("EDITAL Nº 12, DE 8 DE DEZEMBRO DE 2026",
                                  "O Reitor torna pública a abertura de inscrições do concurso público para Professor."))
    resultado = dou.parse_xml(_xml("EDITAL Nº 13 - HOMOLOGAÇÃO DE RESULTADO", "resultado do concurso público"))
    portaria = dou.parse_xml(_xml("PORTARIA Nº 5", "abertura de concurso público", tipo="Portaria"))
    assert dou.e_abertura_de_concurso(abertura)
    assert not dou.e_abertura_de_concurso(resultado) and not dou.e_abertura_de_concurso(portaria)
    a = dou.anuncio_de(abertura)
    assert a.orgao == "Universidade Federal de Santa Catarina" and a.oficial and "#materia=777" in a.url
    assert "abertura de inscrições" in a.texto


def test_dou_descarta_resultado_no_texto_e_selecao_de_alunos():
    trf6 = dou.parse_xml(_xml("EDITAL DE 27 DE NOVEMBRO DE 2026",
                              "DIVULGAÇÃO DAS NOTAS FINAIS DA PROVA DE TÍTULOS E DA RELAÇÃO DOS CANDIDATOS APROVADOS "
                              "NO I CONCURSO PÚBLICO ... período de inscrição", categoria="Poder Judiciário/TRF 6"))
    uffs = dou.parse_xml(_xml("EDITAL Nº 469, DE 27 DE NOVEMBRO DE 2026",
                              "PROCESSO SELETIVO ESPECIAL PARA O CURSO SUPERIOR DE TECNOLOGIA EM DESENVOLVIMENTO RURAL "
                              "A UFFS torna pública a realização do Processo Seletivo Especial para ingresso em 2027/1; "
                              "estarão abertas as inscrições"))
    professor = dou.parse_xml(_xml("EDITAL Nº 12, DE 8 DE DEZEMBRO DE 2026",
                                   "PROCESSO SELETIVO SIMPLIFICADO PARA PROFESSOR SUBSTITUTO. O Reitor torna pública "
                                   "a abertura de inscrições do processo seletivo para contratação de professor."))
    assert not dou.e_abertura_de_concurso(trf6)
    assert not dou.e_abertura_de_concurso(uffs)
    assert dou.e_abertura_de_concurso(professor)


def test_dou_orgao_da_hierarquia():
    assert dou.orgao_de("Ministério da Educação/Universidade Federal de Santa Maria/Pró-Reitoria de Gestão de Pessoas") \
        == "Universidade Federal de Santa Maria"
    assert dou.orgao_de("Ministério da Educação/Instituto Federal de Educação, Ciência e Tecnologia do Amazonas/"
                        "Campus Itacoatiara") == "Instituto Federal de Educação, Ciência e Tecnologia do Amazonas"
    assert dou.orgao_de("Poder Judiciário/Tribunal Regional do Trabalho da 2ª Região") \
        == "Tribunal Regional do Trabalho da 2ª Região"
    assert dou.orgao_de("Ministério da Saúde/Secretaria Executiva/Subsecretaria de Assuntos Administrativos") \
        == "Ministério da Saúde"
    assert dou.orgao_de("Defensoria Pública da União") == "Defensoria Pública da União"
    assert dou.orgao_de("Ministério da Educação/Fundação Universidade Federal do Pampa") \
        == "Fundação Universidade Federal do Pampa"


def test_dou_zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.xml", _xml("EDITAL Nº 1", "torna pública a abertura das inscrições do concurso público"))
        z.writestr("b.xml", b"<xml>quebrado")
    assert len(dou.materias_do_zip(buf.getvalue())) == 1


def test_dou_lista_de_aprovados_com_titulo_longo():
    cnu = dou.parse_xml(_xml("EDITAL Nº 99, DE 27 DE NOVEMBRO DE 2026",
                             "EDITAL Nº 99, DE 27 DE NOVEMBRO DE 2026 CONCURSO PÚBLICO NACIONAL UNIFICADO DO GOVERNO "
                             "FEDERAL PARA PROVIMENTO DE VAGAS E FORMAÇÃO DO BANCO DE CANDIDATOS EM LISTA DE ESPERA - "
                             "CPNU1 Lista de candidatos aprovados na 2ª convocação do Concurso Público Nacional "
                             "Unificado; inscrições encerradas", categoria="Ministério da Gestão"))
    assert not dou.e_abertura_de_concurso(cnu)


def test_dou_junta_pedacos_da_mesma_materia():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("515_20261201_777-1.xml", _xml("EDITAL Nº 99", "CONCURSO PÚBLICO NACIONAL UNIFICADO RESULTADO FINAL"))
        z.writestr("515_20261201_777-2.xml", _xml("", "219 Ministério da Agricultura / Aprovado dentro do número de vagas"))
    (m,) = dou.materias_do_zip(buf.getvalue())
    assert m["identifica"] == "EDITAL Nº 99"
    assert m["texto"].startswith("CONCURSO PÚBLICO NACIONAL UNIFICADO") and "Aprovado dentro" in m["texto"]
    assert not dou.e_abertura_de_concurso(m)


def test_dou_sem_credenciais(monkeypatch):
    monkeypatch.delenv("INLABS_EMAIL", raising=False)
    monkeypatch.delenv("INLABS_SENHA", raising=False)
    with pytest.raises(dou.SemCredenciais):
        dou.buscar()


# ------------------------------------------------------- pipeline com bancas

def _banca(url, orgao, numero=None, fim=FIM, hora=None, provisorio=False, fonte="legalle"):
    return Anuncio(fonte=fonte, url=url, orgao=orgao, uf="", prazo_fim=fim, prazo_fim_hora=hora,
                   oficial=True, numero=numero, orgao_provisorio=provisorio, titulo=orgao)


def test_banca_fora_da_uf_descartada_sem_usar_o_modelo(mundo):
    from conftest import texto_edital

    mundo.cfg.update(ufs=["RS"])
    mundo.anunciar_fonte(_banca("leg/1", "Município de Garopaba", "003/2026"),
                         texto_edital("Município de Garopaba", FIM, numero="003/2026") + " Garopaba - SC")
    r = mundo.rodar()
    assert r["descartados_apos_leitura"] == {"UF": 1} and mundo.llm.chamadas == 0
    mundo.rodar()
    assert mundo.lidos.count("leg/1") == 1  # não é baixada de novo todo dia


def test_mesmo_concurso_no_pci_e_na_banca_vira_um_e_prefere_link_oficial(mundo):
    from conftest import texto_edital

    mundo.anunciar("pci/garopaba", "Prefeitura de Garopaba", "SC", FIM, numero="003/2026")
    mundo.anunciar_fonte(_banca("leg/2577", "Município de Garopaba", "003/2026", hora="18:00"),
                         texto_edital("Município de Garopaba", FIM, numero="003/2026") + " Garopaba - SC")
    r = mundo.rodar()
    linhas = mundo.store.listar()
    assert len(linhas) == 1 and r["na_lista"] == 1
    assert linhas[0]["url_edital"] == "leg/2577" and linhas[0]["url_oficial"] == 1
    assert mundo.ultima().count("Garopaba") == 1


def test_mesmo_concurso_sem_numero_no_pci_casa_pelo_prazo(mundo):
    from conftest import texto_edital

    mundo.anunciar("pci/x", "Prefeitura de Xaxim", "SC", FIM, numero="")
    mundo.anunciar_fonte(_banca("fep/xaxim", "FEPESE 2026psxaxim", provisorio=True, fonte="fepese", fim=None),
                         texto_edital("Prefeitura Municipal de Xaxim", FIM, numero="01/2026") + " Xaxim - SC")
    mundo.rodar()
    assert len(mundo.store.listar()) == 1


def test_prorrogacao_vista_na_banca_vira_aviso_e_nao_edital_novo(mundo):
    """Liberato (01/12): PCI até 08/12 (já enviado), Legalle até 18/12, mesmo início 09/11."""
    from conftest import texto_edital

    inicio, fim_pci, fim_banca = HOJE - timedelta(days=20), HOJE + timedelta(days=2), HOJE + timedelta(days=12)
    mundo.anunciar("pci/lib", "Fundação Liberato", "RS", fim_pci, inicio=inicio, numero="")
    mundo.rodar()
    assert len(mundo.enviadas) == 1
    mundo.anunciar_fonte(_banca("leg/lib", "Fundação Liberato", "001/2026", fim=fim_banca),
                         texto_edital("Fundação Liberato", fim_banca, inicio=inicio, numero="001/2026") + " Novo Hamburgo - RS")
    r = mundo.rodar()
    assert len(mundo.store.listar()) == 1
    assert r["na_lista"] == 0 and r["prorrogados"] == 1


def test_dou_uf_do_texto_nao_descarta_antes_do_modelo_e_modelo_decide_br(mundo):
    """Edital nacional do DOU que cita 'Brasília - DF': o modelo diz BR e entra pelos nacionais."""
    from conftest import texto_edital

    mundo.cfg.update(ufs=["RS", "SC"], incluir_nacionais=True)
    a = Anuncio(fonte="dou", url="dou/1", orgao="Ministério da Gestão", uf="", oficial=True, titulo="Edital 99")
    a.texto = texto_edital("Ministério da Gestão", FIM, numero="99/2026") + " Brasília - DF"
    mundo.anunciar_fonte(a, a.texto)
    original = mundo.llm.json

    def com_br(*args, **kw):
        obj, bruto, motivo = original(*args, **kw)
        obj["uf"] = "BR"
        return obj, bruto, motivo

    mundo.llm.json = com_br
    r = mundo.rodar()
    assert r["descartados_apos_leitura"] == {} and mundo.llm.chamadas == 1
    assert mundo.store.listar()[0]["uf"] == "BR" and r["na_lista"] == 1


def test_banca_com_uf_da_pagina_e_modelo_concorda(mundo):
    from conftest import texto_edital

    mundo.anunciar_fonte(_banca("leg/g", "Município de Garopaba", "003/2026"),
                         texto_edital("Município de Garopaba", FIM, numero="003/2026") + " Garopaba - SC")
    mundo.rodar(enviar=False)
    assert mundo.store.listar()[0]["uf"] == "SC"  # o modelo falso não informa UF: fica a da página


def test_concurso_e_seletivo_mesmo_prazo_numeros_diferentes_nao_juntam(mundo):
    from conftest import texto_edital

    mundo.anunciar("pci/a", "Prefeitura de Ibirama", "SC", FIM, numero="01/2026")
    mundo.anunciar_fonte(_banca("leg/b", "Município de Ibirama", "05/2026"),
                         texto_edital("Município de Ibirama", FIM, numero="05/2026") + " Ibirama - SC")
    mundo.rodar()
    assert len(mundo.store.listar()) == 2


def test_horario_da_listagem_da_banca(mundo):
    from conftest import texto_edital

    mundo.anunciar_fonte(_banca("leg/h", "Município de Garopaba", "003/2026", fim=HOJE, hora="18:00"),
                         texto_edital("Município de Garopaba", HOJE, numero="003/2026") + " Garopaba - SC")
    mundo.rodar(enviar=False)
    assert mundo.store.listar()[0]["prazo_fim_hora"] == "18:00"
