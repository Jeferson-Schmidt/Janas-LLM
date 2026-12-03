"""
Fluxo diário (CLAUDE.md seção 3):
descoberta (várias fontes) -> pré-filtro -> já visto? -> leitura da página ->
pré-filtro com UF/salário da página -> extração + validação -> deduplicação
(inclusive entre fontes) -> banco -> lista do dia + prorrogações -> entrega ->
marcar notificado (só se a entrega deu certo).
"""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from . import notify, rules
from .dedupe import chave, normalizar_numero, parecidos
from .extract import extrair
from .llm import ServidorFora
from .net import Bloqueado, Proibido
from .sources import Anuncio, salario_do_texto, uf_do_texto


@dataclass
class Dependencias:
    buscar_anuncios: Callable[[], list[Anuncio]]
    buscar_texto: Callable[[Anuncio], str]       # texto de um anúncio (página, PDF cortado...)
    llm: object                                  # health() e json(), como llm.JanasLLM
    entregar: Callable[[list[str]], None]
    agora: Callable[[], datetime] = rules.agora


def _campos(anuncio: Anuncio, ex) -> dict:
    return {
        "orgao": ex.orgao, "uf": ex.uf, "banca": ex.banca, "ano": ex.ano,
        "numero": ex.numero_edital, "titulo": anuncio.titulo,
        "prazo_inicio": ex.prazo_inicio.isoformat() if ex.prazo_inicio else None,
        "prazo_fim": ex.prazo_fim.isoformat() if ex.prazo_fim else None,
        "prazo_fim_hora": ex.prazo_fim_hora, "fonte_prazo": ex.fonte_prazo or None,
        "salario_max": ex.salario_max, "salario_listagem": anuncio.salario_max,
        "cargos_total": ex.cargos_total, "cargos": ex.cargos, "niveis": anuncio.niveis,
        "ufs_provas": ex.ufs_provas,
        "url_edital": anuncio.url, "oficial": anuncio.oficial, "avisos": ex.avisos,
    }


def resolver_chave(store, ex) -> str:
    """
    A chave do edital. Se ela ainda não existe, procura o mesmo concurso vindo
    de outra fonte com o nome do órgão escrito de outro jeito: mesma UF e
    número de edital, ou mesma UF e mesmo prazo final, com órgão parecido.
    """
    k = chave(ex.orgao, ex.uf, ex.ano, ex.numero_edital, ex.cargos)
    if store.por_chave(k) or not ex.uf:
        return k
    if ex.numero_edital:
        alvo = normalizar_numero(ex.numero_edital)
        for r in store.por_numero(ex.uf, ex.ano, ex.numero_edital):
            if normalizar_numero(r["numero"]) == alvo and parecidos(r["orgao"], ex.orgao):
                return r["chave"]
    # Mesmo prazo final, ou mesmo INÍCIO das inscrições (não muda numa
    # prorrogação: Liberato saiu no PCI até 08/12 e na banca até 18/12).
    candidatos = []
    if ex.prazo_fim:
        candidatos += store.por_prazo(ex.uf, ex.prazo_fim.isoformat())
    if ex.prazo_inicio:
        candidatos += store.por_inicio(ex.uf, ex.prazo_inicio.isoformat())
    for r in candidatos:
        # Mesma prefeitura pode ter concurso e processo seletivo nas mesmas
        # datas: com números diferentes, são editais diferentes.
        if r["numero"] and ex.numero_edital and normalizar_numero(r["numero"]) != normalizar_numero(ex.numero_edital):
            continue
        if parecidos(r["orgao"], ex.orgao):
            return r["chave"]
    return k


def _guardar_falha(pasta: Path | None, anuncio: Anuncio, ex, log) -> None:
    """Resposta bruta do modelo quando o JSON falhou, para diagnóstico."""
    if not pasta or (not ex.falha_motivo and not ex.falha_bruto):
        return
    pasta.mkdir(parents=True, exist_ok=True)
    nome = re.sub(r"[^a-z0-9]+", "-", anuncio.url.lower().rstrip("/").rsplit("/", 1)[-1])[:80] or "edital"
    arquivo = pasta / f"{anuncio.fonte}-{nome}.txt"
    arquivo.write_text(f"url: {anuncio.url}\nparada: {ex.falha_motivo}\n\n{ex.falha_bruto}", encoding="utf-8")
    log(f"   resposta do modelo guardada em {arquivo}")


def enriquecer(a: Anuncio, texto: str) -> None:
    """UF e maior salário tirados da página, quando a listagem não traz (bancas, DOU)."""
    if not a.uf:
        # Primeiro o começo (cabeçalho do edital); depois o texto todo.
        a.uf = uf_do_texto(a.orgao, texto[:6000]) or uf_do_texto(texto)
        a.uf_inferida = bool(a.uf)
    if a.salario_max is None:
        a.salario_max = salario_do_texto(texto)


def executar(cfg: dict, store, deps: Dependencias, pasta_listas: Path, enviar: bool = True,
             log: Callable[[str], None] = print, pasta_falhas: Path | None = None) -> dict:
    inicio = time.perf_counter()
    momento = deps.agora()
    hoje = momento.date()
    resumo: dict = {"anuncios": 0, "descartados": {}, "ja_vistos": 0, "descartados_apos_leitura": {},
                    "extraidos": 0, "adiados": 0, "revisao_manual": 0, "falhas_leitura": 0,
                    "na_lista": 0, "prorrogados": 0, "enviado": False, "arquivo_lista": None}

    # O servidor precisa estar no ar ANTES de qualquer coisa: sem ele nada é
    # extraído e nada é marcado como notificado (critério do CLAUDE.md).
    modelo = deps.llm.health()
    log(f"janas-server ok, modelo {modelo}")

    limpos = store.limpar(hoje, cfg["limpar_vencidos_apos_dias"], cfg["limpar_revisao_apos_dias"])
    resumo["limpos"] = limpos["editais"]
    if limpos["editais"]:
        log(f"limpeza: {limpos['editais']} edital(is) vencido(s) há mais de {cfg['limpar_vencidos_apos_dias']} "
            f"dia(s) (ou em revisão há mais de {cfg['limpar_revisao_apos_dias']}) apagado(s)")

    anuncios = deps.buscar_anuncios()
    resumo["anuncios"] = len(anuncios)
    motivos: Counter = Counter()
    a_extrair: list[Anuncio] = []
    for a in anuncios:
        motivo = rules.pre_filtro(a, cfg, hoje)
        if motivo:
            motivos[motivo] += 1
            continue
        visto = store.visto(a.url)
        if visto:
            resumo["ja_vistos"] += 1
            if visto["edital_id"]:
                store.atualizar_salario_listagem(visto["edital_id"], a.salario_max)
            nova = a.prazo_fim.isoformat() if a.prazo_fim else None
            if visto["edital_id"] and nova and nova > (visto["prazo_listagem"] or "") \
                    and a.situacao in ("prorrogado", "reaberto"):
                store.atualizar_prazo_listagem(visto["edital_id"], nova, a.situacao)
                store.marcar_visto(a.url, visto["edital_id"], nova)
                log(f"prazo estendido pela listagem: {a.orgao} -> {nova}")
            continue
        a_extrair.append(a)
    resumo["descartados"] = dict(motivos)
    log(f"{len(anuncios)} anúncios; descartados no pré-filtro: {dict(motivos)}; "
        f"já vistos: {resumo['ja_vistos']}; para ler: {len(a_extrair)}")

    # Prazo mais curto primeiro (sem prazo na listagem: por último); o
    # excedente fica para a próxima execução.
    a_extrair.sort(key=lambda a: a.prazo_fim or hoje.replace(year=hoje.year + 10))
    limite = cfg["max_extracoes_por_execucao"]
    pos_leitura: Counter = Counter()
    bloqueadas: set[str] = set()
    for n, a in enumerate(a_extrair, start=1):
        if resumo["extraidos"] >= limite:
            resumo["adiados"] = len(a_extrair) - n + 1
            break
        if a.fonte in bloqueadas:
            continue
        t0 = time.perf_counter()
        try:
            texto = a.texto if a.texto is not None else deps.buscar_texto(a)
        except Bloqueado as exc:
            log(f"fonte {a.fonte} recusou ({exc}); parando as leituras dela por hoje, sem insistir")
            bloqueadas.add(a.fonte)
            resumo["falhas_leitura"] += 1
            continue
        except Proibido as exc:
            log(f"não lido ({exc})")
            resumo["falhas_leitura"] += 1
            continue
        except Exception as exc:
            log(f"falha ao ler {a.url}: {type(exc).__name__}: {exc}")
            resumo["falhas_leitura"] += 1
            continue

        # Bancas e DOU não trazem UF/salário na lista: confere com a página,
        # antes de gastar o modelo.
        enriquecer(a, texto)
        # No DOU o primeiro "Cidade - UF" do texto não diz onde ficam as vagas
        # (edital nacional citando "Brasília - DF"): a UF fica para o modelo.
        motivo = rules.pre_filtro(a, cfg, hoje, checar_uf=not (a.fonte == "dou" and a.uf_inferida))
        if motivo:
            pos_leitura[motivo] += 1
            store.marcar_visto(a.url, None, a.prazo_fim.isoformat() if a.prazo_fim else None)
            continue

        ex = extrair(deps.llm, a, texto, cfg)
        _guardar_falha(pasta_falhas, a, ex, log)
        k = resolver_chave(store, ex)
        status = "novo" if ex.prazo_fim else "revisao_manual"
        edital_id, novo = store.gravar(k, _campos(a, ex), a.url, status)
        store.marcar_visto(a.url, edital_id, a.prazo_fim.isoformat() if a.prazo_fim else None)
        resumo["extraidos"] += 1
        resumo["revisao_manual"] += status == "revisao_manual"
        resumo["falhas_json"] = resumo.get("falhas_json", 0) + bool(ex.falha_motivo or ex.falha_bruto)
        cargos = f"{len(ex.cargos)} cargo(s) nos filtros" + (f" de {ex.cargos_total}" if ex.cargos_total else "")
        if ex.ufs_provas:
            cargos += f", provas em {', '.join(ex.ufs_provas)}"
        log(f"[{resumo['extraidos']}/{min(limite, len(a_extrair))}] {a.fonte}: {ex.orgao} ({ex.uf or '?'}): "
            f"registro {'novo' if novo else 'atualizado'}, status {status}, prazo {ex.prazo_fim} "
            f"({ex.fonte_prazo or '-'}), {cargos}, {time.perf_counter() - t0:.0f} s"
            + (f"; avisos: {'; '.join(ex.avisos)}" if ex.avisos else ""))
    resumo["descartados_apos_leitura"] = dict(pos_leitura)
    if pos_leitura:
        log(f"descartados depois de ler a página (sem usar o modelo): {dict(pos_leitura)}")

    itens = rules.lista_do_dia(store.candidatos(), cfg, momento)
    prorr = rules.prorrogados(store.notificados(), cfg, momento)
    resumo["na_lista"], resumo["prorrogados"] = len(itens), len(prorr)
    log(f"lista do dia: {len(itens)} edital(is) novo(s), {len(prorr)} prorrogado(s)")

    if itens or prorr or cfg["avisar_lista_vazia"]:
        mensagens = notify.montar(itens, prorr, hoje, cfg)
        resumo["arquivo_lista"] = str(notify.salvar_copia(mensagens, pasta_listas, momento))
        ids = [i.row["id"] for i in itens]
        if enviar:
            try:
                deps.entregar(mensagens)
            except Exception:
                store.marcar_pendentes(ids)  # saem de novo na próxima execução
                raise
            store.marcar_notificados(ids)
            store.marcar_prorrogacao_avisada([r["id"] for r in prorr])
            resumo["enviado"] = True
            log(f"lista enviada ({len(mensagens)} mensagem(ns)); {len(ids)} marcado(s) como notificado")
        else:
            log("modo sem envio: nada foi marcado como notificado")

    tokens = getattr(deps.llm, "tokens", None)
    if tokens:
        resumo["tokens"] = dict(tokens)
    resumo["segundos"] = round(time.perf_counter() - inicio, 1)
    return resumo


def _fonte_da_url(url: str) -> str:
    for trecho, fonte in (("pciconcursos", "pci"), ("legalleconcursos", "legalle"),
                          ("objetivas.com.br", "objetiva"), ("fepese.org.br", "fepese"), ("in.gov.br", "dou")):
        if trecho in url:
            return fonte
    return "pci"


def reler_falhas(cfg: dict, store, deps: Dependencias, pasta_falhas: Path | None = None,
                 log: Callable[[str], None] = print) -> dict:
    """
    Relê os editais cuja extração falhou (JSON inválido), com o prompt atual.
    Não envia nada: os já notificados continuam notificados (regra de não
    repetir); os ainda não enviados saem na próxima execução normal.
    Também preenche o "até R$ X" da listagem nos registros antigos.
    """
    resumo = {"falhas": 0, "corrigidos": 0, "ainda_com_falha": 0, "listagem_preenchida": 0}
    deps.llm.health()
    listagem = {a.url: a for a in deps.buscar_anuncios()}
    for url, a in listagem.items():
        visto = store.visto(url)
        if visto and visto["edital_id"] and a.salario_max is not None:
            store.atualizar_salario_listagem(visto["edital_id"], a.salario_max)
            resumo["listagem_preenchida"] += 1
    linhas = store.com_falha_de_extracao()
    resumo["falhas"] = len(linhas)
    for n, row in enumerate(linhas, start=1):
        url = json.loads(row["fontes_json"] or "[]")[0]
        a = listagem.get(url) or Anuncio(
            fonte=_fonte_da_url(url), url=url, orgao=row["orgao"], uf=row["uf"] or "", titulo=row["titulo"] or "",
            salario_max=row["salario_listagem"],
            prazo_fim=date.fromisoformat(row["prazo_fim"]) if row["prazo_fim"] else None,
            niveis=json.loads(row["niveis_json"] or "[]"))
        t0 = time.perf_counter()
        try:
            texto = a.texto if a.texto is not None else deps.buscar_texto(a)
            ex = extrair(deps.llm, a, texto, cfg)
            _guardar_falha(pasta_falhas, a, ex, log)
        except Bloqueado as exc:
            log(f"site recusou ({exc}); parando, sem insistir")
            break
        except ServidorFora:
            raise
        except Exception as exc:
            log(f"falha ao ler {url}: {type(exc).__name__}: {exc}")
            continue
        if ex.falha_motivo or ex.falha_bruto:
            resumo["ainda_com_falha"] += 1
            log(f"[{n}/{len(linhas)}] {row['orgao']}: falhou de novo ({ex.falha_motivo})")
            continue
        store.reescrever_extracao(row["id"], chave(ex.orgao, ex.uf, ex.ano, ex.numero_edital, ex.cargos),
                                  _campos(a, ex))
        resumo["corrigidos"] += 1
        log(f"[{n}/{len(linhas)}] {row['orgao']}: {len(ex.cargos)} cargo(s) nos filtros"
            + (f" de {ex.cargos_total}" if ex.cargos_total else "") + f", {time.perf_counter() - t0:.0f} s")
    return resumo


def resumo_texto(resumo: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in resumo.items() if k != "arquivo_lista")
