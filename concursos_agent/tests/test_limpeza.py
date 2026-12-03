"""Limpeza automática de vencidos e lista da interface só com inscrições abertas."""

from __future__ import annotations

from datetime import date, timedelta

HOJE = date(2026, 12, 10)


def test_limpeza_apaga_so_vencidos_ha_mais_de_n_dias(mundo):
    mundo.anunciar("u/velho", "Órgão Velho", "RS", HOJE + timedelta(days=1))
    mundo.anunciar("u/recente", "Órgão Recente", "RS", HOJE + timedelta(days=8))
    mundo.anunciar("u/ativo", "Órgão Ativo", "RS", HOJE + timedelta(days=30))
    mundo.rodar()
    mundo.momento += timedelta(days=12)  # Velho venceu há 11 dias, Recente há 4
    r = mundo.rodar()
    assert r["limpos"] == 1
    orgaos = {row["orgao"] for row in mundo.store.listar()}
    assert orgaos == {"Órgão Recente", "Órgão Ativo"}
    assert mundo.store.visto("u/velho") is None and mundo.store.visto("u/ativo") is not None


def test_limpeza_zero_dias_apaga_no_dia_seguinte(mundo):
    mundo.cfg.update(limpar_vencidos_apos_dias=0)
    mundo.anunciar("u/a", "Órgão A", "RS", HOJE)
    mundo.rodar()
    mundo.momento += timedelta(days=1)
    assert mundo.rodar()["limpos"] == 1 and mundo.store.listar() == []


def test_prorrogacao_logo_depois_do_prazo_ainda_e_reconhecida(mundo):
    """Com a folga padrão (7 dias), uma prorrogação 2 dias após o prazo vira aviso, não edital novo."""
    fim = HOJE + timedelta(days=1)
    mundo.anunciar("u/p", "Câmara P", "SC", fim)
    mundo.rodar()
    mundo.momento += timedelta(days=3)
    mundo.anunciar("u/p-retif", "Câmara P", "SC", fim + timedelta(days=20))
    r = mundo.rodar()
    assert r["limpos"] == 0 and r["na_lista"] == 0 and r["prorrogados"] == 1


def test_revisao_manual_parada_e_apagada(mundo):
    mundo.anunciar("u/sem", "Órgão Sem Prazo", "MG", None)
    mundo.rodar()
    mundo.store.con.execute("UPDATE editais SET atualizado_em = '2026-10-01T00:00:00'")
    mundo.store.con.commit()
    assert mundo.rodar()["limpos"] == 1


def test_listar_so_ativos(mundo):
    mundo.anunciar("u/a", "Órgão A", "RS", HOJE + timedelta(days=2))
    mundo.anunciar("u/b", "Órgão B", "RS", HOJE + timedelta(days=20))
    mundo.rodar()
    depois = HOJE + timedelta(days=5)
    assert {r["orgao"] for r in mundo.store.listar(ativos_em=depois)} == {"Órgão B"}
    assert len(mundo.store.listar()) == 2
