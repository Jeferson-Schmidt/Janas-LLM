"""
Planilhas anexadas no chat web (.csv, .xls, .xlsx).

Duas partes, pensadas para não estourar o contexto do modelo:
  - ficha(): resumo gerado SEM o modelo (abas, colunas, tipos, linhas,
    exemplos, estatísticas). Vai junto da mensagem do usuário.
  - consultar(): operações fixas (linhas, filtrar, agrupar, estatísticas,
    distintos, ordenar) que o modelo pede pela ferramenta consultar_planilha.
    Não há execução de código: só estas operações, sobre os dados em memória.

A planilha fica só na memória da sessão (nada é gravado em disco). As
fórmulas do .xlsx valem pelo último valor calculado pelo Excel; macros nunca
são executadas.
"""

from __future__ import annotations

import csv
import io
import re
import statistics
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

EXTENSOES = {".csv", ".xls", ".xlsx"}
MAX_BYTES = 20 * 1024 * 1024
MAX_LINHAS = 200_000          # somando as abas; o resto é ignorado (com aviso)
MAX_RESULTADO = 50            # linhas devolvidas por consulta
FICHA_MAX_CHARS = 7000


class PlanilhaInvalida(Exception):
    pass


@dataclass
class Aba:
    nome: str
    colunas: list[str]
    linhas: list[list[Any]]


@dataclass
class Planilha:
    id: str
    nome: str
    abas: list[Aba]
    avisos: list[str] = field(default_factory=list)

    def aba(self, nome: str | None) -> Aba:
        if not nome:
            return self.abas[0]
        alvo = _norm(nome)
        for a in self.abas:
            if _norm(a.nome) == alvo:
                return a
        raise ValueError(f"aba '{nome}' não existe; abas: {', '.join(a.nome for a in self.abas)}")


# --------------------------------------------------------------------------
# Leitura
# --------------------------------------------------------------------------

def _norm(texto: str) -> str:
    t = unicodedata.normalize("NFKD", str(texto)).lower()
    return " ".join("".join(c for c in t if not unicodedata.combining(c)).split())


def _limpar(valor: Any) -> Any:
    if isinstance(valor, str):
        valor = valor.strip()
        return valor if valor else None
    if isinstance(valor, float) and valor.is_integer() and abs(valor) < 1e15:
        return int(valor)
    return valor


def _cabecalho(primeira: list[Any]) -> list[str]:
    nomes, vistos = [], Counter()
    for i, v in enumerate(primeira):
        nome = str(v).strip() if v not in (None, "") else f"Coluna {i + 1}"
        vistos[nome] += 1
        nomes.append(nome if vistos[nome] == 1 else f"{nome} ({vistos[nome]})")
    return nomes


def _montar_aba(nome: str, linhas: list[list[Any]]) -> Aba | None:
    linhas = [[_limpar(v) for v in l] for l in linhas]
    linhas = [l for l in linhas if any(v is not None for v in l)]
    if not linhas:
        return None
    largura = max(len(l) for l in linhas)
    linhas = [l + [None] * (largura - len(l)) for l in linhas]
    # Corta colunas totalmente vazias à direita.
    while largura and all(l[largura - 1] is None for l in linhas):
        largura -= 1
        linhas = [l[:largura] for l in linhas]
    return Aba(nome=nome, colunas=_cabecalho(linhas[0]), linhas=linhas[1:])


def _numero_br(texto: str) -> Any:
    """'1.234,56' -> 1234.56 ; '12,5%' -> 12.5 ; senão devolve o texto."""
    t = texto.strip().replace("R$", "").replace("%", "").strip()
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})*(,\d+)?|-?\d+(,\d+)?", t):
        return float(t.replace(".", "").replace(",", "."))
    if re.fullmatch(r"-?\d+(\.\d+)?", t):
        return float(t)
    return texto


def _ler_csv(dados: bytes) -> list[Aba]:
    for codificacao in ("utf-8-sig", "cp1252"):
        try:
            texto = dados.decode(codificacao)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialeto = csv.Sniffer().sniff(texto[:20000], delimiters=";,\t|")
    except csv.Error:
        class dialeto(csv.excel):  # não altera o csv.excel global
            delimiter = ";" if texto[:2000].count(";") > texto[:2000].count(",") else ","
    linhas = [[_numero_br(v) if isinstance(v, str) else v for v in l] for l in csv.reader(io.StringIO(texto), dialeto)]
    aba = _montar_aba("CSV", linhas)
    return [aba] if aba else []


def _ler_xlsx(dados: bytes) -> list[Aba]:
    import openpyxl

    # data_only: valor calculado das fórmulas; read_only: não carrega estilos.
    livro = openpyxl.load_workbook(io.BytesIO(dados), read_only=True, data_only=True)
    abas = []
    for folha in livro.worksheets:
        aba = _montar_aba(folha.title, [list(l) for l in folha.iter_rows(values_only=True)])
        if aba:
            abas.append(aba)
    livro.close()
    return abas


def _ler_xls(dados: bytes) -> list[Aba]:
    import xlrd

    livro = xlrd.open_workbook(file_contents=dados)
    abas = []
    for folha in livro.sheets():
        linhas = []
        for r in range(folha.nrows):
            linha = []
            for c in range(folha.ncols):
                cel = folha.cell(r, c)
                if cel.ctype == xlrd.XL_CELL_DATE:
                    try:
                        linha.append(xlrd.xldate.xldate_as_datetime(cel.value, livro.datemode))
                    except Exception:
                        linha.append(cel.value)
                else:
                    linha.append(cel.value)
            linhas.append(linha)
        aba = _montar_aba(folha.name, linhas)
        if aba:
            abas.append(aba)
    return abas


def ler(nome: str, dados: bytes, ident: str) -> Planilha:
    ext = ("." + nome.rsplit(".", 1)[-1].lower()) if "." in nome else ""
    if ext not in EXTENSOES:
        raise PlanilhaInvalida(f"formato não aceito ({ext or 'sem extensão'}); use .csv, .xls ou .xlsx")
    if len(dados) > MAX_BYTES:
        raise PlanilhaInvalida(f"arquivo grande demais ({len(dados) // 1_000_000} MB; limite {MAX_BYTES // 1_000_000} MB)")
    try:
        abas = {".csv": _ler_csv, ".xlsx": _ler_xlsx, ".xls": _ler_xls}[ext](dados)
    except PlanilhaInvalida:
        raise
    except Exception as exc:
        raise PlanilhaInvalida(f"não foi possível ler o arquivo ({type(exc).__name__}): confira se é mesmo {ext}") from exc
    if not abas:
        raise PlanilhaInvalida("a planilha está vazia")
    pl = Planilha(id=ident, nome=nome, abas=abas)
    total = 0
    for a in abas:
        if total + len(a.linhas) > MAX_LINHAS:
            corte = max(0, MAX_LINHAS - total)
            pl.avisos.append(f"aba '{a.nome}' cortada em {corte} de {len(a.linhas)} linhas (limite {MAX_LINHAS})")
            a.linhas = a.linhas[:corte]
        total += len(a.linhas)
    return pl


# --------------------------------------------------------------------------
# Ficha (sem o modelo)
# --------------------------------------------------------------------------

def _tipo(valores: list[Any]) -> str:
    cheios = [v for v in valores if v is not None]
    if not cheios:
        return "vazia"
    if all(isinstance(v, bool) for v in cheios):
        return "sim/não"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in cheios):
        return "número"
    if all(isinstance(v, (date, datetime)) for v in cheios):
        return "data"
    return "texto"


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if isinstance(v, int) and not isinstance(v, bool):
        return f"{v:,}".replace(",", ".")
    if isinstance(v, datetime):
        return v.strftime("%d/%m/%Y %H:%M") if (v.hour or v.minute) else v.strftime("%d/%m/%Y")
    if isinstance(v, date):
        return v.strftime("%d/%m/%Y")
    s = str(v).replace("\n", " ")
    return s if len(s) <= 60 else s[:57] + "..."


def _tabela(colunas: list[str], linhas: list[list[Any]]) -> str:
    cab = "| " + " | ".join(colunas) + " |"
    sep = "|" + "---|" * len(colunas)
    corpo = ["| " + " | ".join(_fmt(v) for v in l) + " |" for l in linhas]
    return "\n".join([cab, sep, *corpo])


def _resumo_coluna(nome: str, valores: list[Any]) -> str:
    tipo = _tipo(valores)
    cheios = [v for v in valores if v is not None]
    vazios = len(valores) - len(cheios)
    partes = [f"{nome} ({tipo}" + (f", {vazios} vazios" if vazios else "") + ")"]
    if tipo == "número" and cheios:
        partes.append(f"mín {_fmt(min(cheios))}, máx {_fmt(max(cheios))}, média {_fmt(statistics.fmean(cheios))}, "
                      f"soma {_fmt(sum(cheios))}")
    elif tipo == "data" and cheios:
        partes.append(f"de {_fmt(min(cheios))} a {_fmt(max(cheios))}")
    elif tipo == "texto" and cheios:
        contagem = Counter(str(v) for v in cheios)
        if len(contagem) <= max(20, len(cheios) // 2):
            partes.append(f"{len(contagem)} valores distintos; mais comuns: "
                          + ", ".join(f"{_fmt(k)} ({n})" for k, n in contagem.most_common(5)))
        else:
            partes.append(f"{len(contagem)} valores distintos")
    return ": ".join(partes)


def ficha(pl: Planilha) -> str:
    blocos = [f"Arquivo: {pl.nome} (id {pl.id}) — {len(pl.abas)} aba(s)"]
    blocos += [f"Aviso: {a}" for a in pl.avisos]
    for a in pl.abas:
        colunas = list(zip(*a.linhas)) if a.linhas else [[] for _ in a.colunas]
        blocos.append(f"\n## Aba '{a.nome}': {len(a.linhas)} linha(s) de dados, {len(a.colunas)} coluna(s)")
        blocos.append("Colunas:\n" + "\n".join(f"- {_resumo_coluna(n, list(v))}" for n, v in zip(a.colunas, colunas)))
        if a.linhas:
            exemplo_cols = a.colunas[:12]
            mostradas = min(5, len(a.linhas))
            blocos.append(f"Primeiras {mostradas} de {len(a.linhas)} linhas (SÓ EXEMPLO: não calcule totais com elas; "
                          "use consultar_planilha):\n" + _tabela(exemplo_cols, [l[:12] for l in a.linhas[:5]]))
    texto = "\n".join(blocos)
    if len(texto) > FICHA_MAX_CHARS:
        texto = texto[:FICHA_MAX_CHARS] + "\n[... ficha cortada; use consultar_planilha para ver mais ...]"
    return texto


# --------------------------------------------------------------------------
# Consultas (ferramenta consultar_planilha)
# --------------------------------------------------------------------------

OPERACOES = ("linhas", "filtrar", "agrupar", "estatisticas", "distintos", "ordenar")


def _indice(aba: Aba, coluna: str | None) -> int:
    if not coluna:
        raise ValueError("informe a coluna")
    alvo = _norm(coluna)
    for i, nome in enumerate(aba.colunas):
        if _norm(nome) == alvo:
            return i
    if re.fullmatch(r"[A-Za-z]{1,2}", coluna.strip()):  # letra do Excel: A, B, ..., AA
        n = 0
        for ch in coluna.strip().upper():
            n = n * 26 + (ord(ch) - 64)
        if n - 1 < len(aba.colunas):
            return n - 1
    for i, nome in enumerate(aba.colunas):  # trecho do nome
        if alvo and alvo in _norm(nome):
            return i
    raise ValueError(f"coluna '{coluna}' não existe na aba '{aba.nome}'; colunas: {', '.join(aba.colunas)}")


def _comparavel(v: Any, alvo: Any) -> tuple[Any, Any]:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if isinstance(alvo, str):
            convertido = _numero_br(alvo)
            alvo = convertido if isinstance(convertido, float) else alvo
        return v, alvo
    if isinstance(v, (date, datetime)) and isinstance(alvo, str):
        for formato in ("%d/%m/%Y", "%Y-%m-%d"):
            try:
                d = datetime.strptime(alvo.strip(), formato)
                return (v if isinstance(v, datetime) else datetime(v.year, v.month, v.day)), d
            except ValueError:
                continue
    return _norm(v), _norm(alvo)


def _passa(v: Any, operador: str, alvo: Any) -> bool:
    if operador in ("vazio", "nao_vazio"):
        return (v is None) == (operador == "vazio")
    if v is None:
        return False
    if operador == "contem":
        return _norm(alvo) in _norm(v)
    a, b = _comparavel(v, alvo)
    try:
        return {"=": a == b, "!=": a != b, ">": a > b, ">=": a >= b, "<": a < b, "<=": a <= b}[operador]
    except TypeError:
        return False
    except KeyError:
        raise ValueError("operador deve ser =, !=, >, >=, <, <=, contem, vazio ou nao_vazio") from None


def _numeros(valores) -> list[float]:
    return [float(v) for v in valores if isinstance(v, (int, float)) and not isinstance(v, bool)]


def consultar(pl: Planilha, operacao: str, aba: str | None = None, coluna: str | None = None,
              operador: str | None = None, valor: Any = None, por: str | None = None,
              funcao: str | None = None, inicio: int | None = None, fim: int | None = None,
              ordem: str | None = None, limite: int | None = None) -> str:
    a = pl.aba(aba)
    limite = max(1, min(MAX_RESULTADO, int(limite or MAX_RESULTADO)))
    cabecalho = f"[{pl.nome} / aba '{a.nome}']"

    if operacao == "linhas":
        i = max(1, int(inicio or 1))
        f = min(len(a.linhas), int(fim or i + 19), i + MAX_RESULTADO - 1)
        linhas = a.linhas[i - 1:f]
        return f"{cabecalho} linhas {i} a {f} de {len(a.linhas)}:\n" + _tabela(a.colunas, linhas)

    if operacao == "filtrar":
        c = _indice(a, coluna)
        op = operador or "="
        achadas = [l for l in a.linhas if _passa(l[c], op, valor)]
        texto = f"{cabecalho} {len(achadas)} linha(s) com '{a.colunas[c]}' {op} {valor if valor is not None else ''}"
        if len(achadas) > limite:
            texto += f" (mostrando {limite})"
        return texto + ":\n" + _tabela(a.colunas, achadas[:limite]) if achadas else texto + "."

    if operacao == "agrupar":
        g = _indice(a, por or coluna)
        fn = (funcao or "contar").lower()
        if fn not in ("contar", "soma", "media", "min", "max"):
            raise ValueError("funcao deve ser contar, soma, media, min ou max")
        alvo = None
        if fn != "contar":
            if coluna and _norm(coluna) != _norm(a.colunas[g]):
                alvo = _indice(a, coluna)
            else:
                # O modelo costuma esquecer a coluna do valor: com uma única
                # coluna numérica (fora a de agrupamento) não há dúvida.
                numericas = [i for i, n in enumerate(a.colunas)
                             if i != g and _tipo([l[i] for l in a.linhas]) == "número"]
                if len(numericas) == 1:
                    alvo = numericas[0]
                else:
                    raise ValueError(
                        f"para {fn} informe em 'coluna' a coluna numérica (por = '{a.colunas[g]}' é o agrupamento); "
                        f"colunas numéricas: {', '.join(a.colunas[i] for i in numericas) or 'nenhuma'}")
        grupos: dict[Any, list[Any]] = {}
        for l in a.linhas:
            grupos.setdefault(l[g], []).append(l[alvo] if alvo is not None else 1)
        resultado = []
        for chave, vals in grupos.items():
            nums = _numeros(vals)
            if fn == "contar":
                r = len(vals)
            elif fn == "soma":
                r = sum(nums)
            elif fn == "media":
                r = statistics.fmean(nums) if nums else None
            elif fn == "min":
                r = min(nums) if nums else None
            else:
                r = max(nums) if nums else None
            resultado.append([chave, r])
        resultado.sort(key=lambda x: (x[1] is None, -(x[1] or 0)))
        nome_valor = "contagem" if fn == "contar" else f"{fn} de {a.colunas[alvo]}"
        texto = f"{cabecalho} {len(resultado)} grupo(s) por '{a.colunas[g]}'"
        if len(resultado) > limite:
            texto += f" (mostrando os {limite} maiores)"
        return texto + ":\n" + _tabela([a.colunas[g], nome_valor], resultado[:limite])

    if operacao == "estatisticas":
        c = _indice(a, coluna)
        valores = [l[c] for l in a.linhas]
        nums = _numeros(valores)
        vazios = sum(1 for v in valores if v is None)
        if not nums:
            return f"{cabecalho} '{a.colunas[c]}' não é numérica: use 'distintos'. {len(valores) - vazios} preenchidos, {vazios} vazios."
        return (f"{cabecalho} '{a.colunas[c]}': {len(nums)} valores numéricos, {vazios} vazios; "
                f"soma {_fmt(sum(nums))}; média {_fmt(statistics.fmean(nums))}; mediana {_fmt(statistics.median(nums))}; "
                f"mín {_fmt(min(nums))}; máx {_fmt(max(nums))}"
                + (f"; desvio padrão {_fmt(statistics.stdev(nums))}" if len(nums) > 1 else ""))

    if operacao == "distintos":
        c = _indice(a, coluna)
        contagem = Counter(l[c] for l in a.linhas)
        texto = f"{cabecalho} '{a.colunas[c]}': {len(contagem)} valor(es) distinto(s)"
        if len(contagem) > limite:
            texto += f" (mostrando os {limite} mais frequentes)"
        return texto + ":\n" + _tabela([a.colunas[c], "ocorrências"], [[k, n] for k, n in contagem.most_common(limite)])

    if operacao == "ordenar":
        c = _indice(a, coluna)
        desc = (ordem or "desc").lower().startswith("desc")
        com_valor = [l for l in a.linhas if l[c] is not None]
        try:
            com_valor.sort(key=lambda l: l[c], reverse=desc)
        except TypeError:
            com_valor.sort(key=lambda l: _norm(l[c]), reverse=desc)
        return (f"{cabecalho} {limite} primeira(s) por '{a.colunas[c]}' ({'maior' if desc else 'menor'} primeiro):\n"
                + _tabela(a.colunas, com_valor[:limite]))

    raise ValueError(f"operacao deve ser uma de: {', '.join(OPERACOES)}")
