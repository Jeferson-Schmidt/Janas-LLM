"""Concursos com prova nas UFs do filtro (pedido de 01/12/2026)."""

from __future__ import annotations

from datetime import date, timedelta

from src.extract import uf_no_texto, ufs_provas_validas
from src.sources import Anuncio

HOJE = date(2026, 12, 10)
FIM = HOJE + timedelta(days=10)


def test_nacional_com_prova_no_rs_entra_mesmo_sem_incluir_nacionais(mundo):
    mundo.cfg.update(ufs=["RS"], incluir_nacionais=False, incluir_provas_nas_ufs=True)
    mundo.anunciar("pci/br1", "Ministério da Saúde", "BR", FIM, provas="Porto Alegre (RS), Curitiba (PR)")
    mundo.anunciar("pci/br2", "Agência Nacional X", "BR", FIM, provas="Recife (PE), Belém (PA)")
    r = mundo.rodar()
    texto = mundo.ultima()
    assert "Ministério da Saúde" in texto and "Provas em: RS, PR" in texto
    assert "Agência Nacional X" not in texto
    assert r["descartados"].get("UF", 0) == 0  # os dois nacionais foram lidos para saber onde é a prova


def test_federal_com_sede_em_outra_uf_e_prova_no_rs(mundo):
    from conftest import texto_edital

    mundo.cfg.update(ufs=["RS"], incluir_nacionais=False)
    a = Anuncio(fonte="dou", url="dou/2", orgao="Universidade Federal Y", uf="", oficial=True, titulo="Edital 5")
    a.texto = texto_edital("Universidade Federal Y", FIM, numero="5/2026", provas="Brasília (DF) e Porto Alegre (RS)")
    mundo.anunciar_fonte(a, a.texto)
    original = mundo.llm.json

    def com_df(*args, **kw):
        obj, bruto, motivo = original(*args, **kw)
        obj["uf"] = "DF"
        return obj, bruto, motivo

    mundo.llm.json = com_df
    r = mundo.rodar()
    assert r["na_lista"] == 1
    assert "<b>Universidade Federal Y</b> (DF)" in mundo.ultima() and "Provas em: DF, RS" in mundo.ultima()


def test_desligado_volta_ao_comportamento_antigo(mundo):
    mundo.cfg.update(ufs=["RS"], incluir_nacionais=False, incluir_provas_nas_ufs=False)
    mundo.anunciar("pci/br1", "Ministério da Saúde", "BR", FIM, provas="Porto Alegre (RS)")
    r = mundo.rodar()
    assert r["descartados"].get("UF") == 1 and mundo.enviadas == []


def test_uf_de_prova_precisa_estar_no_texto():
    avisos: list[str] = []
    texto = "Provas em Porto Alegre (RS), no Paraná e em Santa Catarina."
    assert ufs_provas_validas(["RS", "PR", "SC", "SP", "XX", "RS"], texto, avisos) == ["RS", "PR", "SC"]
    assert avisos == ["UF de prova SP não aparece no texto; descartada"]
    assert uf_no_texto("RS", "Porto Alegre/RS") and uf_no_texto("RS", "Porto Alegre - RS")
    assert not uf_no_texto("RS", "PRESSUPOSTOS")  # sigla dentro de palavra não conta
