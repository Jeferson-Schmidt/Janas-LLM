"""Um teste por critério de aceite (CLAUDE.md seção 8), mais as decisões de 01/12."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from src.llm import ServidorFora
from src.notify import EntregaFalhou
from src.rules import TZ

HOJE = date(2026, 12, 10)


def test_1_prazo_de_ontem_nao_aparece(mundo):
    mundo.anunciar("u/ontem", "Prefeitura Ontem", "SC", HOJE - timedelta(days=1))
    r = mundo.rodar()
    assert r["descartados"].get("prazo vencido") == 1
    assert mundo.enviadas == []


def test_2_prazo_de_hoje_aparece(mundo):
    mundo.anunciar("u/hoje", "Prefeitura Hoje", "SC", HOJE)
    mundo.rodar()
    assert "Prefeitura Hoje" in mundo.ultima()


def test_2b_horario_do_edital_vale(mundo):
    mundo.momento = datetime(2026, 12, 10, 15, 0, tzinfo=TZ)
    mundo.anunciar("u/14h", "Prefeitura Quatorze", "SC", HOJE, hora="14:00")
    mundo.anunciar("u/23h", "Prefeitura Noite", "SC", HOJE)
    mundo.rodar()
    assert "Prefeitura Noite" in mundo.ultima()
    assert "Prefeitura Quatorze" not in mundo.ultima()  # encerrou às 14h


def test_3_duas_vezes_no_mesmo_dia_segunda_vazia(mundo):
    mundo.anunciar("u/a", "Órgão A", "RS", HOJE + timedelta(days=5))
    mundo.rodar()
    assert len(mundo.enviadas) == 1
    r = mundo.rodar()
    assert r["na_lista"] == 0 and len(mundo.enviadas) == 1  # nada enviado de novo
    assert mundo.llm.chamadas == 1  # e a notícia não foi relida


def test_4_dia_seguinte_nao_reaparece_nem_por_outra_fonte(mundo):
    mundo.anunciar("u/a", "Órgão A", "RS", HOJE + timedelta(days=5))
    mundo.rodar()
    mundo.momento += timedelta(days=1)
    mundo.anunciar("outra-fonte/a", "Órgão A", "RS", HOJE + timedelta(days=5))  # mesma chave
    r = mundo.rodar()
    assert r["na_lista"] == 0 and len(mundo.enviadas) == 1


def test_5_mesmo_concurso_em_duas_fontes_vira_um_item(mundo):
    fim = HOJE + timedelta(days=5)
    mundo.anunciar("pci/a", "TRT 4ª Região", "RS", fim)
    mundo.anunciar("dou/a", "TRT 4ª Região", "RS", fim)
    r = mundo.rodar()
    assert r["na_lista"] == 1
    assert mundo.ultima().count("TRT 4ª Região") == 1
    assert len(mundo.store.listar()) == 1


def test_6_retificacao_atualiza_sem_duplicar_e_avisa_prorrogacao(mundo):
    fim = HOJE + timedelta(days=3)
    mundo.anunciar("u/orig", "Câmara X", "SC", fim)
    mundo.rodar()
    novo_fim = fim + timedelta(days=10)
    mundo.momento += timedelta(days=1)
    mundo.anunciar("u/retif", "Câmara X", "SC", novo_fim)  # notícia de retificação, mesmo edital
    r = mundo.rodar()
    assert len(mundo.store.listar()) == 1
    assert mundo.store.listar()[0]["prazo_fim"] == novo_fim.isoformat()
    assert r["na_lista"] == 0 and r["prorrogados"] == 1
    assert "Prazos prorrogados" in mundo.ultima() and "Câmara X" in mundo.ultima()
    mundo.momento += timedelta(days=1)
    r = mundo.rodar()
    assert r["prorrogados"] == 0  # o aviso sai uma vez só


def test_6b_prorrogacao_so_na_listagem_estende_o_prazo(mundo):
    fim = HOJE + timedelta(days=2)
    mundo.anunciar("u/p", "Prefeitura P", "PR", fim)
    mundo.rodar()
    mundo.momento += timedelta(days=1)
    mundo.anunciar("u/p", "Prefeitura P", "PR", fim + timedelta(days=7), situacao="prorrogado", fim_texto=fim)
    r = mundo.rodar()
    assert r["prorrogados"] == 1 and mundo.llm.chamadas == 1  # sem reler a notícia


def test_7_sem_prazo_vai_para_revisao_manual(mundo):
    mundo.anunciar("u/sem", "Órgão Sem Prazo", "MG", None)
    r = mundo.rodar()
    assert r["revisao_manual"] == 1 and r["na_lista"] == 0
    assert mundo.status()["Órgão Sem Prazo"] == "revisao_manual"


def test_8_falha_na_entrega_nada_notificado_e_sai_no_dia_seguinte(mundo):
    mundo.anunciar("u/a", "Órgão A", "RS", HOJE + timedelta(days=5))
    mundo.falhar_entrega = True
    with pytest.raises(EntregaFalhou):
        mundo.rodar()
    assert mundo.status()["Órgão A"] == "pendente"
    mundo.falhar_entrega = False
    mundo.momento += timedelta(days=1)
    mundo.rodar()
    assert "Órgão A" in mundo.ultima()
    assert mundo.status()["Órgão A"] == "notificado"


def test_9_filtros_de_salario_e_orgao(mundo):
    fim = HOJE + timedelta(days=5)
    mundo.cfg.update(salario_minimo=8000.0, orgaos_excluir=["*Câmara*"])
    mundo.anunciar("u/rico", "TRT Rico", "RS", fim, salario="12.000,00")
    mundo.anunciar("u/pobre", "Prefeitura Pobre", "RS", fim, salario_max=3000.0, salario="3.000,00")
    mundo.anunciar("u/camara", "Câmara Excluída", "RS", fim, salario="15.000,00")
    r = mundo.rodar()
    texto = mundo.ultima()
    assert "TRT Rico" in texto and "Prefeitura Pobre" not in texto and "Câmara Excluída" not in texto
    assert r["descartados"] == {"salário": 1, "órgão": 1}


def test_excluir_prefeitura_pega_os_nomes_das_bancas():
    from src.rules import _orgao_ok
    from src.settings import normalize_config

    cfg = normalize_config({"orgaos_excluir": ["Prefeitura*"]})
    for nome in ("Prefeitura de Garopaba", "Município de Tio Hugo", "Prefeitura Municipal de Xaxim", "PM Concórdia"):
        assert not _orgao_ok(nome, cfg), nome
    for nome in ("Câmara Municipal de Soledade", "Fundação Municipal de Saúde de São Leopoldo", "TRT 4ª Região"):
        assert _orgao_ok(nome, cfg), nome
    inc = normalize_config({"orgaos_incluir": ["TRT*", "*Joinville*", "Receita"]})
    assert _orgao_ok("TRT 4ª Região", inc) and _orgao_ok("Prefeitura de Joinville", inc)
    assert _orgao_ok("Receita Federal", inc) and not _orgao_ok("Câmara de Blumenau", inc)


def test_filtro_uf_e_nacionais(mundo):
    fim = HOJE + timedelta(days=5)
    mundo.cfg.update(ufs=["SC"], incluir_nacionais=True)
    mundo.anunciar("u/sc", "Prefeitura SC", "SC", fim)
    mundo.anunciar("u/sp", "Prefeitura SP", "SP", fim)
    mundo.anunciar("u/br", "Ministério Nacional", "BR", fim)
    mundo.rodar()
    texto = mundo.ultima()
    assert "Prefeitura SC" in texto and "Ministério Nacional" in texto and "Prefeitura SP" not in texto


def test_inscricao_ainda_nao_aberta_entra_com_aviso(mundo):
    mundo.anunciar("u/futuro", "Órgão Futuro", "RS", HOJE + timedelta(days=30),
                   inicio=HOJE + timedelta(days=5))
    mundo.rodar()
    assert "abrem em 15/12/2026" in mundo.ultima()


def test_servidor_fora_nada_e_marcado(mundo):
    mundo.anunciar("u/a", "Órgão A", "RS", HOJE + timedelta(days=5))
    mundo.llm.fora = True
    with pytest.raises(ServidorFora):
        mundo.rodar()
    assert mundo.store.listar() == [] and mundo.enviadas == []


def test_vencido_nunca_listado_reaberto_entra_uma_vez(mundo):
    mundo.anunciar("u/r", "Órgão R", "RS", HOJE + timedelta(days=1))
    mundo.rodar(enviar=False)  # lido e gravado, mas nunca enviado
    assert mundo.status()["Órgão R"] == "novo"
    mundo.momento += timedelta(days=5)  # venceu sem ser listado
    r = mundo.rodar()
    assert r["na_lista"] == 0 and mundo.enviadas == []
    mundo.anunciar("u/r2", "Órgão R", "RS", HOJE + timedelta(days=20))  # notícia de reabertura
    mundo.rodar()
    assert "Órgão R" in mundo.ultima() and len(mundo.store.listar()) == 1
    mundo.momento += timedelta(days=1)
    assert mundo.rodar()["na_lista"] == 0  # entra uma vez só


def test_modo_sem_envio_nao_marca(mundo):
    mundo.anunciar("u/a", "Órgão A", "RS", HOJE + timedelta(days=5))
    r = mundo.rodar(enviar=False)
    assert r["na_lista"] == 1 and mundo.enviadas == []
    assert mundo.status()["Órgão A"] == "novo"


def test_limite_de_extracoes_prioriza_prazo_curto(mundo):
    mundo.cfg.update(max_extracoes_por_execucao=1)
    mundo.anunciar("u/longe", "Órgão Longe", "RS", HOJE + timedelta(days=30))
    mundo.anunciar("u/perto", "Órgão Perto", "RS", HOJE + timedelta(days=2))
    r = mundo.rodar()
    assert r["adiados"] == 1 and "Órgão Perto" in mundo.ultima()
