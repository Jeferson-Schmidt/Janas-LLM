"""Correções da primeira execução real (01/12/2026)."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta

from src.pipeline import reler_falhas
from src.store import Store

HOJE = date(2026, 12, 10)
FIM = HOJE + timedelta(days=5)


def cargo(nome, salario=None, escolaridade="Superior"):
    return {"nome": nome, "vagas": 1, "cadastro_reserva": False, "salario": salario, "escolaridade": escolaridade}


def test_salario_parcial_usa_o_ate_da_listagem(mundo):
    """Câmara de São Francisco do Sul: só o Motorista tinha salário (4.912); a listagem diz até 10.924."""
    mundo.cfg.update(salario_minimo=10000.0)
    mundo.anunciar("u/camara", "Câmara SFS", "SC", FIM, salario_max=10924.72,
                   cargos=[cargo("Motorista", 4912.43, "Fundamental"), cargo("Advogado")])
    mundo.rodar()
    assert "Câmara SFS" in mundo.ultima()


def test_todos_os_salarios_conhecidos_abaixo_do_minimo_fica_fora(mundo):
    mundo.cfg.update(salario_minimo=10000.0)
    mundo.anunciar("u/baixo", "Prefeitura Baixa", "SC", FIM, salario_max=10500.0,
                   cargos=[cargo("Médico", 9000.0), cargo("Enfermeiro", 5000.0)])
    mundo.rodar()
    assert mundo.enviadas == []


def test_nenhum_cargo_nos_filtros_fica_fora(mundo):
    """O modelo, com os filtros no prompt, devolve lista vazia de um edital com 30 cargos."""
    mundo.cfg.update(salario_minimo=10000.0)
    mundo.anunciar("u/vazio", "Prefeitura Vazia", "SC", FIM, salario_max=12000.0, cargos=[], total=30)
    r = mundo.rodar()
    assert mundo.store.listar()[0]["cargos_total"] == 30
    assert r["na_lista"] == 0 and mundo.enviadas == []


def test_bolsas_de_pos_graduacao_ficam_fora(mundo):
    mundo.anunciar("u/titulo", "UNESC", "SC", FIM, titulo="UNESC abre seletivo para doutorado com bolsas")
    mundo.anunciar("u/cargos", "Universidade X", "SC", FIM,
                   cargos=[cargo("Estudante do mestrado em Materiais"), cargo("Doutorando em Materiais")])
    r = mundo.rodar()
    assert r["descartados"].get("não é emprego") == 1  # pelo título, antes do modelo
    assert mundo.enviadas == []  # o outro: todos os cargos são de pós-graduação


def test_bolsa_familia_nao_e_confundido_com_bolsa(mundo):
    mundo.anunciar("u/pf", "Prefeitura PF", "SC", FIM,
                   cargos=[cargo("Entrevistador do Programa Bolsa Família", 10000.0)])
    mundo.rodar()
    assert "Prefeitura PF" in mundo.ultima()


def test_telegram_mostra_primeiro_os_cargos_do_filtro_e_avisa_sem_salario(mundo):
    mundo.cfg.update(salario_minimo=10000.0)
    cargos = [cargo(f"Auxiliar {i}") for i in range(8)] + [cargo("Médico", 15000.0)]
    mundo.anunciar("u/ordem", "Prefeitura Ordem", "SC", FIM, salario_max=15000.0, cargos=cargos)
    mundo.anunciar("u/semsal", "Prefeitura Sem Salário", "SC", FIM, salario_max=12000.0,
                   cargos=[cargo("Analista"), cargo("Contador")])
    mundo.rodar()
    texto = mundo.ultima()
    bloco = texto.split("Prefeitura Ordem")[1]
    assert bloco.index("Médico") < bloco.index("Auxiliar 0")
    assert "salário por cargo não informado na notícia; até R$ 12.000,00" in texto


def test_prompt_leva_os_filtros(mundo):
    mundo.cfg.update(salario_minimo=10000.0, niveis=["superior"])
    mundo.anunciar("u/p", "Órgão P", "RS", FIM)
    mundo.rodar()
    p = mundo.llm.ultimo_prompt
    assert "R$ 10.000,00" in p and "superior" in p and "no máximo 15" in p and "mestrado" in p


def test_falha_de_json_guarda_resposta_e_reler_corrige_sem_reenviar(mundo):
    mundo.anunciar("u/f", "Prefeitura Falha", "SC", FIM, falhar=True)
    r = mundo.rodar()
    assert r["falhas_json"] == 1
    arquivos = list((mundo.tmp / "falhas").glob("*.txt"))
    assert len(arquivos) == 1 and "parada: length" in arquivos[0].read_text(encoding="utf-8")
    assert "Prefeitura Falha" in mundo.ultima()  # foi enviado com os dados da listagem
    enviadas_antes = len(mundo.enviadas)

    # Releitura com o modelo agora respondendo certo.
    mundo.anunciar("u/f", "Prefeitura Falha", "SC", FIM, cargos=[cargo("Médico", 15000.0)])
    rr = reler_falhas(mundo.cfg, mundo.store, mundo.deps(), mundo.tmp / "falhas", log=lambda m: None)
    assert rr["falhas"] == 1 and rr["corrigidos"] == 1
    row = mundo.store.listar()[0]
    assert row["status"] == "notificado" and "Médico" in row["cargos_json"]
    assert "não devolveu JSON" not in row["avisos_json"]
    assert len(mundo.enviadas) == enviadas_antes  # releitura não envia nada
    mundo.momento += timedelta(days=1)
    assert mundo.rodar()["na_lista"] == 0  # e não reaparece


def test_migracao_de_banco_antigo(tmp_path):
    caminho = tmp_path / "antigo.db"
    con = sqlite3.connect(caminho)
    con.execute("CREATE TABLE editais (id INTEGER PRIMARY KEY, chave TEXT UNIQUE NOT NULL, orgao TEXT, uf TEXT, "
                "banca TEXT, ano INTEGER, numero TEXT, titulo TEXT, prazo_inicio TEXT, prazo_fim TEXT, "
                "prazo_fim_hora TEXT, fonte_prazo TEXT, salario_max REAL, cargos_json TEXT, niveis_json TEXT, "
                "url_edital TEXT, fontes_json TEXT, avisos_json TEXT, status TEXT, prazo_notificado TEXT, "
                "primeira_vez TEXT, atualizado_em TEXT, notificado_em TEXT)")
    con.commit()
    con.close()
    s = Store(caminho)
    colunas = {r["name"] for r in s.con.execute("PRAGMA table_info(editais)")}
    s.close()
    assert {"salario_listagem", "cargos_total"} <= colunas


def test_ja_visto_preenche_salario_da_listagem(mundo):
    mundo.anunciar("u/a", "Órgão A", "RS", FIM, salario_max=11000.0)
    mundo.rodar(enviar=False)
    mundo.store.con.execute("UPDATE editais SET salario_listagem = NULL")  # como num banco antigo
    mundo.store.con.commit()
    mundo.rodar(enviar=False)
    assert mundo.store.listar()[0]["salario_listagem"] == 11000.0
