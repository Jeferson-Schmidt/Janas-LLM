"""
DOU, Seção 3, pelo INLABS (Imprensa Nacional): https://inlabs.in.gov.br

O INLABS é o canal oficial de acesso automatizado ao DOU: cadastro gratuito,
login com e-mail e senha, e um ZIP de XMLs por dia e seção. O site público
(in.gov.br) recusa robôs ("Request Rejected", conferido em 01/12/2026), e o
robots.txt do INLABS também fica atrás desse firewall; por isso este cliente
não passa pelo net.Http: o acesso é autenticado e pelo método documentado
pela própria Imprensa Nacional (github.com/Imprensa-Nacional/inlabs).

Credenciais no .env: INLABS_EMAIL e INLABS_SENHA. Sem elas a fonte fica
desligada. Os ZIPs ficam em data\\dou\\ por 7 dias (não baixa o mesmo dia duas
vezes); cada execução olha os últimos 3 dias (o de hoje pode não estar
publicado na hora do agendamento).
"""

from __future__ import annotations

import html
import io
import os
import re
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path
from xml.etree import ElementTree

import httpx

from .. import settings
from . import Anuncio

NOME = "dou"
LOGIN_URL = "https://inlabs.in.gov.br/logar.php"
DOWNLOAD_URL = "https://inlabs.in.gov.br/index.php?p={dia}&dl={dia}-DO3.zip"
PASTA = settings.DATA / "dou"
DIAS = 3
GUARDAR_DIAS = 7

_ABERTURA = re.compile(r"abertura|torna(?:-se)? p[uú]blic[ao]s? .{0,80}inscri|estar[aã]o abertas|per[ií]odo de inscri",
                       re.IGNORECASE)
# Editais que não são abertura: resultados, notas, convocações... O assunto
# costuma estar na primeira linha do texto, não no título ("EDITAL DE 27 DE
# NOVEMBRO DE 2026" + "DIVULGAÇÃO DAS NOTAS FINAIS...": TRF6, 01/12/2026).
_DESCARTE = re.compile(r"resultado|homologa|convoca|retifica|prorroga|nomea|cancel|notas? (?:finais|preliminar)|"
                       r"aprovados|classifica[çc][ãa]o|gabarito|divulga[çc][ãa]o d[aoe]s? (?:notas|resultado|candidatos)",
                       re.IGNORECASE)
# Seleção de alunos não é vaga de emprego (UFFS, 01/12/2026: "Processo Seletivo
# Especial para o Curso Superior de Tecnologia ... ingresso em 2027/1").
_ALUNOS = re.compile(r"vestibular|ingresso (?:em|n[oa]s?) (?:curso|20\d\d)|processo seletivo (?:especial |simplificado )?"
                     r"para (?:o |os )?curso|sele[çc][ãa]o de (?:alunos|discentes|estudantes)|discentes|"
                     r"programa de p[óo]s-gradua|curso superior de|cursos? de gradua[çc][ãa]o",
                     re.IGNORECASE)


class SemCredenciais(Exception):
    pass


def configurado() -> bool:
    return bool(os.environ.get("INLABS_EMAIL") and os.environ.get("INLABS_SENHA"))


def _sem_tags(texto: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", texto or "")).split())


def parse_xml(conteudo: bytes) -> dict | None:
    """Uma matéria do DOU (formato INLABS: <article ...><body><Identifica/>...<Texto/></body></article>)."""
    try:
        raiz = ElementTree.fromstring(conteudo)
    except ElementTree.ParseError:
        return None
    art = raiz if raiz.tag == "article" else raiz.find(".//article")
    if art is None:
        return None
    corpo = art.find("body")

    def campo(nome: str) -> str:
        el = corpo.find(nome) if corpo is not None else None
        return _sem_tags(el.text if el is not None and el.text else "")

    return {
        "id": art.get("idMateria") or art.get("id") or "",
        "tipo": art.get("artType", ""),
        "categoria": art.get("artCategory", ""),
        "data": art.get("pubDate", ""),
        "pdf": art.get("pdfPage", ""),
        "identifica": campo("Identifica"),
        "ementa": campo("Ementa"),
        "texto": campo("Texto"),
    }


def e_abertura_de_concurso(m: dict) -> bool:
    """Filtro barato (sem modelo): edital de abertura de concurso/processo seletivo."""
    if "edital" not in m["tipo"].lower() and "edital" not in m["identifica"].lower():
        return False
    texto = f"{m['identifica']} {m['ementa']} {m['texto'][:3000]}"
    if not re.search(r"concurso p[uú]blico|processo seletivo", texto, re.IGNORECASE):
        return False
    # O assunto fica no começo do texto, às vezes depois de um título longo:
    # "EDITAL Nº 99 ... CONCURSO PÚBLICO NACIONAL UNIFICADO ... CPNU1 Lista de
    # candidatos aprovados na 2ª convocação" (~230 caracteres). 400 pegou certo
    # o CNU (lista de aprovados), o TRT2 (candidata sub judice no resultado
    # final) e o IF Goiás (prorrogação de inscrições) em 01/12/2026.
    assunto = f"{m['identifica']} {m['ementa']} {m['texto'][:400]}"
    if _DESCARTE.search(assunto) or _ALUNOS.search(assunto):
        return False
    return bool(_ABERTURA.search(texto))


_INSTITUICAO = re.compile(
    r"^(Fundação Universidade|Universidade|Instituto|Fundação|Tribunal|Conselho|Agência|Defensoria|"
    r"Ministério Público|Advocacia|Câmara|Senado|Empresa|Banco|Caixa|Comando|Polícia|Departamento|"
    r"Superintendência|Hospital|Colégio|Centro Federal|Escola|Autarquia|Comissão|Companhia|Casa da Moeda)",
    re.IGNORECASE)


def orgao_de(categoria: str) -> str:
    """
    Hierarquia do DOU -> instituição. O último nível é genérico ("Reitoria",
    "Campus Naviraí", "Pró-Reitoria de Gestão de Pessoas"):
      Ministério da Educação/Universidade Federal de Santa Maria/Pró-Reitoria... -> Universidade Federal de Santa Maria
      Poder Judiciário/Tribunal Regional do Trabalho da 2ª Região -> Tribunal Regional do Trabalho da 2ª Região
      Ministério da Saúde/Secretaria Executiva/Subsecretaria... -> Ministério da Saúde
    """
    niveis = [n.strip() for n in categoria.split("/") if n.strip()]
    if not niveis:
        return categoria
    for nivel in niveis:
        if _INSTITUICAO.match(nivel):
            return nivel
    return niveis[1] if niveis[0].lower().startswith("poder ") and len(niveis) > 1 else niveis[0]


def anuncio_de(m: dict) -> Anuncio:
    orgao = orgao_de(m["categoria"])
    url = (m["pdf"] or "https://www.in.gov.br/servicos/diario-oficial-da-uniao") + f"#materia={m['id']}"
    texto = f"{m['identifica']}\n{m['ementa']}\nÓrgão: {m['categoria']}\n{m['texto']}"
    # O título leva a hierarquia inteira: o campus ajuda a achar a UF. Federais
    # sem estado no nome nem no texto (UFSM, Unipampa) ficam com UF vazia e o
    # modelo informa a da sede (extract.SISTEMA); o pré-filtro de UF espera por ele.
    return Anuncio(fonte=NOME, url=url, orgao=orgao, uf="", titulo=f"{m['identifica']} ({m['categoria']})"[:300],
                   oficial=True, texto=texto[:20000])


def materias_do_zip(dados: bytes) -> list[dict]:
    """
    Uma entrada por matéria. O INLABS divide matérias grandes (editais com
    anexos, listas de aprovados) em vários XMLs com o mesmo idMateria: os
    pedaços são juntados na ordem dos arquivos, e o título vem do primeiro.
    Sem isso, um pedaço do meio virava um "edital" sem título (01/12/2026).
    """
    por_id: dict[str, dict] = {}
    ordem: list[str] = []
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        for nome in sorted(z.namelist()):
            if not nome.lower().endswith(".xml"):
                continue
            m = parse_xml(z.read(nome))
            if not m:
                continue
            chave = m["id"] or nome
            if chave not in por_id:
                por_id[chave] = m
                ordem.append(chave)
                continue
            atual = por_id[chave]
            atual["texto"] = f"{atual['texto']} {m['texto']}".strip()
            for campo in ("identifica", "ementa", "tipo", "categoria", "pdf"):
                atual[campo] = atual[campo] or m[campo]
    return [por_id[c] for c in ordem]


def _limpar_cache(hoje: date) -> None:
    if not PASTA.exists():
        return
    for arquivo in PASTA.glob("*-DO3.zip"):  # só os ZIPs deste módulo, um a um
        try:
            dia = date.fromisoformat(arquivo.name[:10])
        except ValueError:
            continue
        if dia < hoje - timedelta(days=GUARDAR_DIAS):
            arquivo.unlink()


def _baixar(cliente: httpx.Client, cookie: str, dia: date) -> bytes | None:
    PASTA.mkdir(parents=True, exist_ok=True)
    cache = PASTA / f"{dia.isoformat()}-DO3.zip"
    if cache.exists() and cache.stat().st_size > 0:
        return cache.read_bytes()
    r = cliente.get(DOWNLOAD_URL.format(dia=dia.isoformat()),
                    headers={"Cookie": f"inlabs_session_cookie={cookie}", "origem": "736372697074"})
    if r.status_code != 200 or not r.content.startswith(b"PK"):
        return None  # dia ainda não publicado, fim de semana ou feriado
    cache.write_bytes(r.content)
    return r.content


def buscar(http=None, hoje: date | None = None) -> list[Anuncio]:
    if not configurado():
        raise SemCredenciais("INLABS_EMAIL/INLABS_SENHA não preenchidos no .env")
    from .. import net  # noqa: F401  (truststore)

    hoje = hoje or date.today()
    _limpar_cache(hoje)
    anuncios: list[Anuncio] = []
    with httpx.Client(timeout=120, follow_redirects=True,
                      headers={"User-Agent": settings.USER_AGENT}) as cliente:
        r = cliente.post(LOGIN_URL, data={"email": os.environ["INLABS_EMAIL"], "password": os.environ["INLABS_SENHA"]},
                         headers={"Content-Type": "application/x-www-form-urlencoded"})
        cookie = cliente.cookies.get("inlabs_session_cookie")
        if not cookie:
            raise PermissionError(f"login no INLABS falhou (HTTP {r.status_code}); confira e-mail e senha no .env")
        for n in range(DIAS):
            dia = hoje - timedelta(days=n)
            dados = _baixar(cliente, cookie, dia)
            if dados:
                anuncios += [anuncio_de(m) for m in materias_do_zip(dados) if e_abertura_de_concurso(m)]
            time.sleep(2)
    return anuncios


def texto(http, anuncio: Anuncio) -> str:
    return anuncio.texto or ""
