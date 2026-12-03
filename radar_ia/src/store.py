"""Banco SQLite do Radar de IA: itens vistos, avaliações, envios e execuções."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS itens (
  chave TEXT PRIMARY KEY,         -- arxiv:<id> | doi:<doi> | t:<hash do título>
  fonte TEXT, tipo TEXT,          -- tipo: artigo | publicado | laboratorio | noticia
  titulo TEXT, url TEXT, autores TEXT, data TEXT,
  categorias_json TEXT, resumo_fonte TEXT, sinais_json TEXT,
  pre_nota REAL,
  status TEXT,                    -- visto | linha_base | avaliado | notificado | falhou
  tema TEXT, relevancia INTEGER, inovacao INTEGER, contribuicao TEXT,
  resumo_pt TEXT, por_que TEXT, nota REAL,
  visto_em TEXT, avaliado_em TEXT, notificado_em TEXT
);
CREATE INDEX IF NOT EXISTS itens_status ON itens(status, nota);
CREATE TABLE IF NOT EXISTS execucoes (
  id INTEGER PRIMARY KEY, inicio TEXT, fim TEXT, status TEXT, resumo_json TEXT, erro TEXT
);
"""


def agora_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Store:
    def __init__(self, caminho: Path) -> None:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(caminho), check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(ESQUEMA)
        self.con.commit()

    def close(self) -> None:
        self.con.close()

    def existe(self, chave: str) -> bool:
        return self.con.execute("SELECT 1 FROM itens WHERE chave = ?", (chave,)).fetchone() is not None

    def tem_fonte(self, fonte: str) -> bool:
        return self.con.execute("SELECT 1 FROM itens WHERE fonte = ? LIMIT 1", (fonte,)).fetchone() is not None

    def inserir(self, item, status: str) -> None:
        self.con.execute(
            "INSERT OR IGNORE INTO itens (chave, fonte, tipo, titulo, url, autores, data, categorias_json, "
            "resumo_fonte, sinais_json, pre_nota, status, visto_em) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (item.chave, item.fonte, item.tipo, item.titulo, item.url, item.autores,
             item.data.isoformat() if item.data else None, json.dumps(item.categorias),
             item.resumo, json.dumps(item.sinais, ensure_ascii=False), item.sinais.get("pre_nota"), status, agora_iso()))
        self.con.commit()

    def gravar_avaliacao(self, chave: str, av) -> None:
        self.con.execute(
            "UPDATE itens SET status = ?, tema = ?, relevancia = ?, inovacao = ?, contribuicao = ?, resumo_pt = ?, "
            "por_que = ?, nota = ?, avaliado_em = ? WHERE chave = ?",
            ("falhou" if av.falhou else "avaliado", av.tema, av.relevancia, av.inovacao, av.contribuicao,
             av.resumo, av.por_que_importa, av.nota, agora_iso(), chave))
        self.con.commit()

    def destaques(self, nota_minima: float, limite: int, dias: int = 3) -> list[sqlite3.Row]:
        """Avaliados ainda não enviados, recentes, com nota mínima: os melhores primeiro."""
        corte = (datetime.now() - timedelta(days=dias)).isoformat(timespec="seconds")
        return self.con.execute(
            "SELECT * FROM itens WHERE status = 'avaliado' AND nota >= ? AND avaliado_em >= ? "
            "ORDER BY nota DESC, pre_nota DESC LIMIT ?", (nota_minima, corte, limite)).fetchall()

    def marcar_notificados(self, chaves: list[str]) -> None:
        agora = agora_iso()
        self.con.executemany("UPDATE itens SET status = 'notificado', notificado_em = ? WHERE chave = ?",
                             [(agora, c) for c in chaves])
        self.con.commit()

    def definir_status(self, chave: str, status: str) -> None:
        self.con.execute("UPDATE itens SET status = ? WHERE chave = ?", (status, chave))
        self.con.commit()

    def listar(self, status: str | None = None, tipo: str | None = None, busca: str | None = None,
               avaliados: bool = True, limite: int = 300) -> list[sqlite3.Row]:
        sql, args = "SELECT * FROM itens WHERE 1 = 1", []
        if avaliados:
            sql += " AND status IN ('avaliado', 'notificado')"
        if status:
            sql += " AND status = ?"
            args.append(status)
        if tipo:
            sql += " AND tipo = ?"
            args.append(tipo)
        if busca:
            sql += " AND (titulo LIKE ? OR resumo_pt LIKE ? OR tema LIKE ?)"
            args += [f"%{busca}%"] * 3
        sql += " ORDER BY COALESCE(avaliado_em, visto_em) DESC, nota DESC LIMIT ?"
        args.append(limite)
        return self.con.execute(sql, args).fetchall()

    def contagem(self) -> dict:
        return {r["status"]: r["n"] for r in self.con.execute("SELECT status, COUNT(*) AS n FROM itens GROUP BY status")}

    def limpar(self, dias_nao_enviados: int, dias_enviados: int) -> int:
        """Apaga linhas específicas antigas; o próprio banco nunca."""
        hoje = datetime.now()
        c1 = (hoje - timedelta(days=dias_nao_enviados)).isoformat(timespec="seconds")
        c2 = (hoje - timedelta(days=dias_enviados)).isoformat(timespec="seconds")
        n = self.con.execute("DELETE FROM itens WHERE status NOT IN ('notificado', 'linha_base') AND visto_em < ?",
                             (c1,)).rowcount
        n += self.con.execute("DELETE FROM itens WHERE status = 'notificado' AND notificado_em < ?", (c2,)).rowcount
        self.con.commit()
        return n

    def iniciar_execucao(self) -> int:
        cur = self.con.execute("INSERT INTO execucoes (inicio, status) VALUES (?, 'rodando')", (agora_iso(),))
        self.con.commit()
        return cur.lastrowid

    def terminar_execucao(self, exec_id: int, status: str, resumo: dict, erro: str = "") -> None:
        self.con.execute("UPDATE execucoes SET fim = ?, status = ?, resumo_json = ?, erro = ? WHERE id = ?",
                         (agora_iso(), status, json.dumps(resumo, ensure_ascii=False), erro, exec_id))
        self.con.commit()

    def execucoes(self, limite: int = 20) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM execucoes ORDER BY id DESC LIMIT ?", (limite,)).fetchall()
