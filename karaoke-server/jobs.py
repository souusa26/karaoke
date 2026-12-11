"""
jobs.py - Fila de processamento com prioridades e dependencias.

Esta fila nao executa nada. Ela so decide qual e o proximo trabalho e registra
o que aconteceu. Quem executa e o worker, em outro modulo. A separacao e o que
torna o escalonamento testavel sem GPU, sem rede e sem Demucs instalado.

Duas regras governam o desenho:

  Disponibilidade progressiva. Uma musica nao fica pronta de uma vez. Assim que
  a separacao termina ela ja e cantavel, mesmo sem letra e sem referencia de
  altura. Cada job concluido levanta a flag correspondente na musica, e a
  interface mostra o que ja da para fazer.

  Prioridade por urgencia real. Alguem esperando para cantar agora nao pode
  ficar atras de um lote de melhoria de qualidade da biblioteca. Como cada job
  dura de segundos a pouco mais de um minuto, preempcao no fim do job corrente
  ja resolve. Nao vale complicar com checkpoint no meio do Demucs.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

from db import Database


class Priority(IntEnum):
    URGENT = 0     # pedida para cantar agora
    SESSION = 1    # fila da sessao
    UPGRADE = 2    # melhoria de qualidade de musica ja existente
    BATCH = 3      # reprocessamento em massa


# Ordem do pipeline e de quem cada etapa depende.
# Cada etapa tem no maximo um pai, entao a arvore cabe numa coluna depends_on.
PIPELINE: list[tuple[str, str | None]] = [
    ("fetch",     None),        # so para fonte remota
    ("normalize", "fetch"),     # ffmpeg, fingerprint, metadados
    ("separate",  "normalize"), # demucs -> instrumental + vocals
    ("reference", "separate"),  # crepe sobre o vocal isolado
    ("lyrics",    "normalize"), # lrclib, em paralelo com a separacao
    ("banner",    "normalize"),
]

# Qual flag da musica cada etapa levanta ao concluir.
UNLOCKS = {
    "separate":  "playable",
    "reference": "has_reference",
    "lyrics":    "has_lyrics",
    "banner":    "has_banner",
}

TERMINAL = ("done", "failed", "cancelled")


@dataclass
class Job:
    id: int
    song_id: int | None
    kind: str
    priority: int
    attempts: int
    payload: dict[str, Any]

    @classmethod
    def from_row(cls, r: sqlite3.Row) -> "Job":
        return cls(
            id=int(r["id"]),
            song_id=r["song_id"],
            kind=r["kind"],
            priority=int(r["priority"]),
            attempts=int(r["attempts"]),
            payload=json.loads(r["payload"]) if r["payload"] else {},
        )


class JobQueue:
    def __init__(self, db: Database):
        self.db = db

    # -- criacao ------------------------------------------------------------

    def enqueue_pipeline(
        self,
        song_id: int,
        priority: Priority = Priority.SESSION,
        needs_fetch: bool = False,
        payload: dict[str, Any] | None = None,
    ) -> list[int]:
        """
        Cria a cadeia inteira de uma musica de uma vez.

        Criar tudo ja ligado permite ao escalonador enxergar o trabalho futuro
        e, principalmente, cancelar os filhos quando um pai falha de vez. Sem
        isso, um fetch que falhou deixa normalize e separate pendentes para
        sempre, e a fila parece travada sem motivo visivel.
        """
        body = json.dumps(payload or {})
        now = time.time()
        ids: dict[str, int] = {}

        for kind, parent in PIPELINE:
            if kind == "fetch" and not needs_fetch:
                continue
            dep = ids.get(parent) if parent else None
            if parent == "fetch" and not needs_fetch:
                dep = None
            cur = self.db.run(
                "INSERT INTO jobs(song_id,kind,priority,state,depends_on,payload,created_at)"
                " VALUES(?,?,?,'pending',?,?,?)",
                song_id, kind, int(priority), dep, body, now,
            )
            ids[kind] = int(cur.lastrowid)

        return list(ids.values())

    def enqueue(
        self, song_id: int | None, kind: str,
        priority: Priority = Priority.SESSION,
        depends_on: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> int:
        cur = self.db.run(
            "INSERT INTO jobs(song_id,kind,priority,state,depends_on,payload,created_at)"
            " VALUES(?,?,?,'pending',?,?,?)",
            song_id, kind, int(priority), depends_on,
            json.dumps(payload or {}), time.time(),
        )
        return int(cur.lastrowid)

    # -- escalonamento ------------------------------------------------------

    def claim(self) -> Job | None:
        """
        Devolve o proximo job executavel e o marca como running.

        Executavel significa pendente, com tentativas restantes, e com o pai ja
        concluido. A ordem e prioridade primeiro, depois ordem de chegada.
        """
        row = self.db.one(
            "SELECT j.* FROM jobs j "
            "LEFT JOIN jobs p ON p.id = j.depends_on "
            "WHERE j.state='pending' "
            "  AND j.attempts < j.max_attempts "
            "  AND (j.depends_on IS NULL OR p.state='done') "
            "ORDER BY j.priority ASC, j.created_at ASC, j.id ASC LIMIT 1"
        )
        if row is None:
            return None
        self.db.run(
            "UPDATE jobs SET state='running', started_at=?, attempts=attempts+1 WHERE id=?",
            time.time(), row["id"],
        )
        job = Job.from_row(row)
        job.attempts += 1
        return job

    def progress(self, job_id: int, value: float) -> None:
        self.db.run("UPDATE jobs SET progress=? WHERE id=?", max(0.0, min(1.0, value)), job_id)

    def complete(self, job_id: int) -> None:
        row = self.db.one("SELECT song_id, kind FROM jobs WHERE id=?", job_id)
        self.db.run(
            "UPDATE jobs SET state='done', progress=1.0, finished_at=?, error=NULL WHERE id=?",
            time.time(), job_id,
        )
        if row and row["song_id"] and row["kind"] in UNLOCKS:
            self.db.mark_song(int(row["song_id"]), **{UNLOCKS[row["kind"]]: 1})

    def fail(self, job_id: int, error: str) -> bool:
        """
        Registra a falha. Devolve True se o job ainda vai tentar de novo.

        Esgotadas as tentativas, cancela a subarvore que dependia dele. Etapas
        opcionais sao a excecao: nao ter letra nao impede cantar, entao a falha
        do lyrics nao derruba nada.
        """
        row = self.db.one("SELECT attempts, max_attempts, kind FROM jobs WHERE id=?", job_id)
        if row is None:
            return False

        retry = int(row["attempts"]) < int(row["max_attempts"])
        state = "pending" if retry else "failed"
        self.db.run(
            "UPDATE jobs SET state=?, error=?, finished_at=? WHERE id=?",
            state, error[:500], None if retry else time.time(), job_id,
        )
        if not retry:
            self._cancel_descendants(job_id)
        return retry

    def _cancel_descendants(self, job_id: int) -> None:
        pending = [job_id]
        while pending:
            parent = pending.pop()
            kids = self.db.q(
                "SELECT id FROM jobs WHERE depends_on=? AND state NOT IN ('done','cancelled')",
                parent,
            )
            for k in kids:
                self.db.run(
                    "UPDATE jobs SET state='cancelled', finished_at=?, "
                    "error='pai falhou' WHERE id=?",
                    time.time(), k["id"],
                )
                pending.append(int(k["id"]))

    # -- prioridade dinamica ------------------------------------------------

    def bump(self, song_id: int, priority: Priority) -> int:
        """
        Promove os jobs pendentes de uma musica.

        Chamado quando alguem coloca a musica na fila de cantores: a posicao na
        fila passa a mandar na prioridade do download. Nunca rebaixa, so sobe,
        porque rebaixar faria uma musica ja urgente voltar para tras ao ser
        enfileirada por outra pessoa.
        """
        cur = self.db.run(
            "UPDATE jobs SET priority=? WHERE song_id=? AND state='pending' AND priority>?",
            int(priority), song_id, int(priority),
        )
        return cur.rowcount

    def requeue_failed(self, song_id: int | None = None) -> int:
        """Retoma o que falhou. E o que o botao atualizar biblioteca dispara."""
        sql = ("UPDATE jobs SET state='pending', attempts=0, error=NULL "
               "WHERE state IN ('failed','cancelled')")
        args: tuple[Any, ...] = ()
        if song_id is not None:
            sql += " AND song_id=?"
            args = (song_id,)
        return self.db.run(sql, *args).rowcount

    # -- leitura ------------------------------------------------------------

    def song_progress(self, song_id: int) -> dict[str, Any]:
        """Estado de preparo de uma musica, para a tela e para a pagina da festa."""
        rows = self.db.q(
            "SELECT kind,state,progress,error FROM jobs WHERE song_id=?", song_id)
        stages = {r["kind"]: {"state": r["state"], "progress": r["progress"],
                              "error": r["error"]} for r in rows}
        done = sum(1 for r in rows if r["state"] == "done")
        song = self.db.song(song_id)
        return {
            "song_id": song_id,
            "stages": stages,
            "fraction": done / len(rows) if rows else 1.0,
            "playable": bool(song["playable"]) if song else False,
            "scorable": bool(song["has_reference"]) if song else False,
            "has_lyrics": bool(song["has_lyrics"]) if song else False,
        }

    def stats(self) -> dict[str, int]:
        rows = self.db.q("SELECT state, COUNT(*) n FROM jobs GROUP BY state")
        out = {s: 0 for s in ("pending", "running", "done", "failed", "cancelled")}
        out.update({r["state"]: int(r["n"]) for r in rows})
        return out
