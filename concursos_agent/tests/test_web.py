"""Interface web: token, editais, revisão manual e filtros (banco e config temporários)."""

from __future__ import annotations

import os

import pytest

os.environ["CONCURSOS_WEB_TOKEN"] = "token-de-teste"

from fastapi.testclient import TestClient  # noqa: E402

from src import settings, web  # noqa: E402
from src.store import Store  # noqa: E402


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DB_PATH", tmp_path / "w.db")
    monkeypatch.setattr(settings, "CONFIG_PATH", tmp_path / "config.yaml")
    monkeypatch.setattr(settings, "LISTAS_DIR", tmp_path / "listas")
    s = Store(tmp_path / "w.db")
    s.gravar("k1", {"orgao": "Prefeitura A", "uf": "SC", "prazo_fim": "2099-01-10", "cargos": []}, "u1", "novo")
    s.gravar("k2", {"orgao": "Órgão Sem Prazo", "uf": "RS", "cargos": []}, "u2", "revisao_manual")
    s.close()
    return TestClient(web.app)


def test_exige_token(cliente):
    assert cliente.get("/api/editais").status_code == 401
    assert cliente.post("/api/login", json={"token": "errado"}).status_code == 401
    assert cliente.post("/api/login", json={"token": "token-de-teste"}).status_code == 200
    assert cliente.get("/api/editais").status_code == 200  # cookie gravado


def test_revisao_manual_definir_prazo(cliente):
    cliente.post("/api/login", json={"token": "token-de-teste"})
    rev = cliente.get("/api/editais?status=revisao_manual").json()
    assert [e["orgao"] for e in rev] == ["Órgão Sem Prazo"]
    r = cliente.post(f"/api/editais/{rev[0]['id']}", json={"acao": "definir_prazo", "prazo_fim": "2099-02-01"})
    assert r.status_code == 200 and r.json()["status"] == "pendente" and r.json()["fonte_prazo"] == "manual"
    assert cliente.post(f"/api/editais/{rev[0]['id']}", json={"acao": "definir_prazo", "prazo_fim": "x"}).status_code == 400


def test_descartar_e_reativar(cliente):
    cliente.post("/api/login", json={"token": "token-de-teste"})
    eid = cliente.get("/api/editais?status=novo").json()[0]["id"]
    assert cliente.post(f"/api/editais/{eid}", json={"acao": "descartar"}).json()["status"] == "descartado"
    assert cliente.post(f"/api/editais/{eid}", json={"acao": "reativar"}).json()["status"] == "pendente"


def test_filtros_gravam_e_validam(cliente):
    cliente.post("/api/login", json={"token": "token-de-teste"})
    r = cliente.put("/api/config", json={"salario_minimo": 8000, "ufs": ["rs", "sc"], "orgaos_incluir": ["TRT*"]})
    assert r.status_code == 200
    c = cliente.get("/api/config").json()
    assert c["salario_minimo"] == 8000.0 and c["ufs"] == ["RS", "SC"] and c["orgaos_incluir"] == ["TRT*"]
    assert cliente.put("/api/config", json={"max_extracoes_por_execucao": "abc"}).status_code == 400


def test_interface_so_mostra_o_que_passa_nos_filtros(cliente):
    cliente.post("/api/login", json={"token": "token-de-teste"})
    cliente.put("/api/config", json={"ufs": ["SC"]})
    padrao = cliente.get("/api/editais").json()
    assert [e["orgao"] for e in padrao] == ["Prefeitura A"]  # o de RS (revisão) fica escondido
    todos = cliente.get("/api/editais?fora=true").json()
    assert {e["orgao"]: e["dentro_dos_filtros"] for e in todos} == {"Prefeitura A": True, "Órgão Sem Prazo": False}
    assert cliente.get("/api/editais?status=revisao_manual").json() == []
    assert len(cliente.get("/api/editais?status=revisao_manual&fora=true").json()) == 1


def test_lista_nao_sai_da_pasta(cliente):
    cliente.post("/api/login", json={"token": "token-de-teste"})
    assert cliente.get("/api/listas/..%2F..%2Fconfig.yaml").status_code == 404
