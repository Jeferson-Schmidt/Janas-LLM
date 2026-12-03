"""Banco SQLite: editais, páginas já lidas e histórico de execuções."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS editais (
  id INTEGER PRIMARY KEY,
  chave TEXT UNIQUE NOT NULL,
  orgao TEXT, uf TEXT, banca TEXT, ano INTEGER, numero TEXT,
  titulo TEXT,
  prazo_inicio TEXT,             -- ISO 8601
  prazo_fim TEXT,                -- ISO 8601
  prazo_fim_hora TEXT,           -- HH:MM, se o texto disser
  fonte_prazo TEXT,              -- texto | listagem
  salario_max REAL,              -- maior salário entre os cargos extraídos
  salario_listagem REAL,         -- "até R$ X" da listagem (vale para cargos sem salário)
  cargos_total INTEGER,          -- cargos do edital ao todo (cargos_json traz só os dos filtros)
  cargos_json TEXT,
  niveis_json TEXT,
  ufs_provas_json TEXT,          -- estados com prova (confirmados no texto)
  url_edital TEXT,
  url_oficial INTEGER,           -- 1: url_edital é da banca/diário oficial (preferido ao agregador)
  fontes_json TEXT,
  avisos_json TEXT,
  status TEXT,                   -- novo | pendente | notificado | descartado | revisao_manual
  prazo_notificado TEXT,         -- prazo_fim enviado por último (detecta prorrogação)
  primeira_vez TEXT, atualizado_em TEXT, notificado_em TEXT
);
CREATE TABLE IF NOT EXISTS vistos (
  url TEXT PRIMARY KEY,
  edital_id INTEGER,
  prazo_listagem TEXT,
  visto_em TEXT
);
CREATE TABLE IF NOT EXISTS meta (
  chave TEXT PRIMARY KEY,
  valor TEXT
);
CREATE TABLE IF NOT EXISTS execucoes (
  id INTEGER PRIMARY KEY,
  inicio TEXT, fim TEXT,
  status TEXT,                   -- ok | erro | rodando
  resumo_json TEXT,
  erro TEXT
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
        # Migração de bancos criados antes destas colunas (01/12/2026).
        existentes = {r["name"] for r in self.con.execute("PRAGMA table_info(editais)")}
        for coluna, tipo in (("salario_listagem", "REAL"), ("cargos_total", "INTEGER"), ("url_oficial", "INTEGER"),
                             ("ufs_provas_json", "TEXT")):
            if coluna not in existentes:
                self.con.execute(f"ALTER TABLE editais ADD COLUMN {coluna} {tipo}")
        self.con.commit()
        self._recalcular_chaves()

    CHAVE_VERSAO = "2"  # 2: prefeitura/município/PM unificados no nome do órgão (dedupe.normalizar_orgao)

    def _recalcular_chaves(self) -> None:
        """Recalcula as chaves quando a normalização muda; em conflito, mantém a antiga."""
        atual = self.con.execute("SELECT valor FROM meta WHERE chave = 'chave_versao'").fetchone()
        if atual and atual["valor"] == self.CHAVE_VERSAO:
            return
        from .dedupe import chave as calcular

        for r in self.con.execute("SELECT id, chave, orgao, uf, ano, numero, cargos_json FROM editais").fetchall():
            nova = calcular(r["orgao"], r["uf"], r["ano"], r["numero"], json.loads(r["cargos_json"] or "[]"))
            if nova != r["chave"] and not self.por_chave(nova):
                self.con.execute("UPDATE editais SET chave = ? WHERE id = ?", (nova, r["id"]))
        self.con.execute("INSERT OR REPLACE INTO meta (chave, valor) VALUES ('chave_versao', ?)", (self.CHAVE_VERSAO,))
        self.con.commit()

    def close(self) -> None:
        self.con.close()

    # ---------------------------------------------------------------- vistos
    def visto(self, url: str) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM vistos WHERE url = ?", (url,)).fetchone()

    def marcar_visto(self, url: str, edital_id: int | None, prazo_listagem: str | None) -> None:
        self.con.execute(
            "INSERT INTO vistos (url, edital_id, prazo_listagem, visto_em) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(url) DO UPDATE SET edital_id = excluded.edital_id, "
            "prazo_listagem = excluded.prazo_listagem, visto_em = excluded.visto_em",
            (url, edital_id, prazo_listagem, agora_iso()),
        )
        self.con.commit()

    # --------------------------------------------------------------- editais
    def por_chave(self, chave: str) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM editais WHERE chave = ?", (chave,)).fetchone()

    def por_id(self, edital_id: int) -> sqlite3.Row | None:
        return self.con.execute("SELECT * FROM editais WHERE id = ?", (edital_id,)).fetchone()

    def gravar(self, chave: str, campos: dict, url_fonte: str, status_novo: str) -> tuple[int, bool]:
        """
        Insere ou atualiza (retificação/prorrogação usam a mesma chave).
        Um edital já notificado ou descartado mantém o status. Devolve (id, novo?).
        """
        agora = agora_iso()
        atual = self.por_chave(chave)
        if atual is None:
            cur = self.con.execute(
                "INSERT INTO editais (chave, orgao, uf, banca, ano, numero, titulo, prazo_inicio, prazo_fim, "
                "prazo_fim_hora, fonte_prazo, salario_max, salario_listagem, cargos_total, cargos_json, "
                "niveis_json, url_edital, url_oficial, fontes_json, avisos_json, status, primeira_vez, atualizado_em, "
                "ufs_provas_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (chave, campos["orgao"], campos["uf"], campos.get("banca"), campos.get("ano"),
                 campos.get("numero"), campos.get("titulo"), campos.get("prazo_inicio"), campos.get("prazo_fim"),
                 campos.get("prazo_fim_hora"), campos.get("fonte_prazo"), campos.get("salario_max"),
                 campos.get("salario_listagem"), campos.get("cargos_total"),
                 json.dumps(campos.get("cargos", []), ensure_ascii=False),
                 json.dumps(campos.get("niveis", []), ensure_ascii=False),
                 campos.get("url_edital") or url_fonte, int(bool(campos.get("oficial"))), json.dumps([url_fonte]),
                 json.dumps(campos.get("avisos", []), ensure_ascii=False), status_novo, agora, agora,
                 json.dumps(campos.get("ufs_provas", []))),
            )
            self.con.commit()
            return cur.lastrowid, True

        fontes = json.loads(atual["fontes_json"] or "[]")
        if url_fonte not in fontes:
            fontes.append(url_fonte)
        # notificado/descartado: ficam como estão (a prorrogação é detectada
        #   pelo prazo_notificado, não pelo status).
        # revisao_manual + agora com prazo: volta a ser "novo".
        # novo/pendente: ficam; uma retificação sem prazo não apaga o prazo
        #   que já existia (COALESCE abaixo), então não rebaixa para revisão.
        status = atual["status"]
        if status == "revisao_manual" and status_novo != "revisao_manual":
            status = "novo"
        # O link enviado é o da banca/diário oficial, se algum já foi visto; senão o mais recente.
        oficial = bool(campos.get("oficial"))
        if oficial or not atual["url_oficial"]:
            url_edital, url_oficial = campos.get("url_edital") or url_fonte, int(oficial)
        else:
            url_edital, url_oficial = atual["url_edital"], atual["url_oficial"]
        self.con.execute(
            "UPDATE editais SET banca = COALESCE(?, banca), ano = COALESCE(?, ano), numero = COALESCE(?, numero), "
            "titulo = ?, prazo_inicio = COALESCE(?, prazo_inicio), prazo_fim = COALESCE(?, prazo_fim), "
            "prazo_fim_hora = ?, fonte_prazo = COALESCE(?, fonte_prazo), salario_max = COALESCE(?, salario_max), "
            "salario_listagem = COALESCE(?, salario_listagem), cargos_total = COALESCE(?, cargos_total), "
            "cargos_json = CASE WHEN ? = '[]' THEN cargos_json ELSE ? END, niveis_json = ?, url_edital = ?, "
            "url_oficial = ?, uf = CASE WHEN uf IS NULL OR uf = '' THEN ? ELSE uf END, "
            "ufs_provas_json = CASE WHEN ? = '[]' THEN ufs_provas_json ELSE ? END, "
            "fontes_json = ?, avisos_json = ?, status = ?, atualizado_em = ? WHERE id = ?",
            (campos.get("banca"), campos.get("ano"), campos.get("numero"), campos.get("titulo"),
             campos.get("prazo_inicio"), campos.get("prazo_fim"), campos.get("prazo_fim_hora"),
             campos.get("fonte_prazo"), campos.get("salario_max"),
             campos.get("salario_listagem"), campos.get("cargos_total"),
             json.dumps(campos.get("cargos", []), ensure_ascii=False),
             json.dumps(campos.get("cargos", []), ensure_ascii=False),
             json.dumps(campos.get("niveis", []), ensure_ascii=False),
             url_edital, url_oficial, campos.get("uf"),
             json.dumps(campos.get("ufs_provas", [])), json.dumps(campos.get("ufs_provas", [])),
             json.dumps(fontes), json.dumps(campos.get("avisos", []), ensure_ascii=False),
             status, agora, atual["id"]),
        )
        self.con.commit()
        return atual["id"], False

    def atualizar_prazo_listagem(self, edital_id: int, prazo_fim: str, situacao: str) -> None:
        """Prorrogação vista só na listagem (a notícia não mudou): estende o prazo."""
        self.con.execute(
            "UPDATE editais SET prazo_fim = ?, fonte_prazo = 'listagem', atualizado_em = ? "
            "WHERE id = ? AND (prazo_fim IS NULL OR prazo_fim < ?)",
            (prazo_fim, agora_iso(), edital_id, prazo_fim),
        )
        self.con.commit()

    def por_numero(self, uf: str, ano: int | None, numero: str) -> list[sqlite3.Row]:
        """Editais da mesma UF e ano com número informado (o pipeline compara número e órgão)."""
        return self.con.execute(
            "SELECT * FROM editais WHERE uf = ? AND (ano = ? OR ? IS NULL) AND numero IS NOT NULL AND numero != ''",
            (uf, ano, ano)).fetchall()

    def por_prazo(self, uf: str, prazo_fim: str) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM editais WHERE uf = ? AND prazo_fim = ?", (uf, prazo_fim)).fetchall()

    def por_inicio(self, uf: str, prazo_inicio: str) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM editais WHERE uf = ? AND prazo_inicio = ?", (uf, prazo_inicio)).fetchall()

    def atualizar_salario_listagem(self, edital_id: int, salario: float | None) -> None:
        """O "até R$ X" da listagem de hoje (preenche registros antigos, que não o guardavam)."""
        if salario is not None:
            self.con.execute("UPDATE editais SET salario_listagem = ? WHERE id = ?", (salario, edital_id))
            self.con.commit()

    def com_falha_de_extracao(self) -> list[sqlite3.Row]:
        return self.con.execute(
            "SELECT * FROM editais WHERE avisos_json LIKE '%não devolveu JSON válido%' "
            "AND status != 'descartado'").fetchall()

    def reescrever_extracao(self, edital_id: int, chave: str, campos: dict) -> None:
        """Releitura de um edital: troca os dados extraídos, mantendo status e histórico de envio."""
        outro = self.por_chave(chave)
        if outro is not None and outro["id"] != edital_id:
            chave = self.por_id(edital_id)["chave"]  # a chave nova já é de outro registro: mantém a antiga
        self.con.execute(
            "UPDATE editais SET chave = ?, uf = COALESCE(NULLIF(?, ''), uf), banca = ?, ano = COALESCE(?, ano), numero = ?, "
            "prazo_inicio = COALESCE(?, prazo_inicio), prazo_fim = COALESCE(?, prazo_fim), prazo_fim_hora = ?, "
            "fonte_prazo = COALESCE(?, fonte_prazo), salario_max = ?, cargos_total = ?, cargos_json = ?, "
            "ufs_provas_json = ?, avisos_json = ?, atualizado_em = ? WHERE id = ?",
            (chave, campos.get("uf"), campos.get("banca"), campos.get("ano"), campos.get("numero"), campos.get("prazo_inicio"),
             campos.get("prazo_fim"), campos.get("prazo_fim_hora"), campos.get("fonte_prazo"),
             campos.get("salario_max"), campos.get("cargos_total"),
             json.dumps(campos.get("cargos", []), ensure_ascii=False), json.dumps(campos.get("ufs_provas", [])),
             json.dumps(campos.get("avisos", []), ensure_ascii=False), agora_iso(), edital_id),
        )
        self.con.commit()

    def candidatos(self) -> list[sqlite3.Row]:
        return self.con.execute(
            "SELECT * FROM editais WHERE status IN ('novo', 'pendente') ORDER BY prazo_fim").fetchall()

    def notificados(self) -> list[sqlite3.Row]:
        return self.con.execute("SELECT * FROM editais WHERE status = 'notificado'").fetchall()

    def marcar_notificados(self, ids: list[int]) -> None:
        agora = agora_iso()
        self.con.executemany(
            "UPDATE editais SET status = 'notificado', notificado_em = ?, prazo_notificado = prazo_fim WHERE id = ?",
            [(agora, i) for i in ids])
        self.con.commit()

    def marcar_prorrogacao_avisada(self, ids: list[int]) -> None:
        self.con.executemany("UPDATE editais SET prazo_notificado = prazo_fim WHERE id = ?", [(i,) for i in ids])
        self.con.commit()

    def marcar_pendentes(self, ids: list[int]) -> None:
        self.con.executemany("UPDATE editais SET status = 'pendente' WHERE id = ? AND status = 'novo'",
                             [(i,) for i in ids])
        self.con.commit()

    def definir_status(self, edital_id: int, status: str, prazo_fim: str | None = None) -> None:
        if prazo_fim:
            self.con.execute("UPDATE editais SET status = ?, prazo_fim = ?, fonte_prazo = 'manual', "
                             "atualizado_em = ? WHERE id = ?", (status, prazo_fim, agora_iso(), edital_id))
        else:
            self.con.execute("UPDATE editais SET status = ?, atualizado_em = ? WHERE id = ?",
                             (status, agora_iso(), edital_id))
        self.con.commit()

    def limpar(self, hoje: date, dias_vencidos: int, dias_revisao: int) -> dict:
        """
        Apaga editais vencidos há mais de dias_vencidos e revisões manuais sem
        prazo paradas há mais de dias_revisao, junto com as notícias lidas
        deles (tabela vistos). Apaga linhas específicas, nunca o banco.
        """
        corte_prazo = (hoje - timedelta(days=dias_vencidos)).isoformat()
        corte_revisao = (hoje - timedelta(days=dias_revisao)).isoformat()
        ids = [r["id"] for r in self.con.execute(
            "SELECT id FROM editais WHERE (prazo_fim IS NOT NULL AND prazo_fim < ?) "
            "OR (status = 'revisao_manual' AND prazo_fim IS NULL AND substr(atualizado_em, 1, 10) < ?)",
            (corte_prazo, corte_revisao))]
        # Páginas lidas e descartadas no filtro pós-leitura (sem edital): esquecidas
        # depois de dias_revisao, para o caso de os filtros mudarem.
        orfas = self.con.execute("DELETE FROM vistos WHERE edital_id IS NULL AND substr(visto_em, 1, 10) < ?",
                                 (corte_revisao,)).rowcount
        self.con.commit()
        if not ids:
            return {"editais": 0, "noticias": orfas}
        marcas = ",".join("?" * len(ids))
        noticias = self.con.execute(f"DELETE FROM vistos WHERE edital_id IN ({marcas})", ids).rowcount
        self.con.execute(f"DELETE FROM editais WHERE id IN ({marcas})", ids)
        self.con.commit()
        return {"editais": len(ids), "noticias": noticias + orfas}

    def listar(self, status: str | None = None, busca: str | None = None, limite: int = 500,
               ativos_em: date | None = None) -> list[sqlite3.Row]:
        """ativos_em: só editais com prazo final nessa data ou depois (ou ainda sem prazo)."""
        sql, args = "SELECT * FROM editais WHERE 1 = 1", []
        if ativos_em:
            sql += " AND (prazo_fim IS NULL OR prazo_fim >= ?)"
            args.append(ativos_em.isoformat())
        if status:
            sql += " AND status = ?"
            args.append(status)
        if busca:
            sql += " AND (orgao LIKE ? OR cargos_json LIKE ? OR banca LIKE ?)"
            args += [f"%{busca}%"] * 3
        sql += " ORDER BY prazo_fim IS NULL, prazo_fim LIMIT ?"
        args.append(limite)
        return self.con.execute(sql, args).fetchall()

    def contagem(self) -> dict:
        return {r["status"]: r["n"] for r in
                self.con.execute("SELECT status, COUNT(*) AS n FROM editais GROUP BY status")}

    # ------------------------------------------------------------- execuções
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
