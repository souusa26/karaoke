"""
db.py - Schema e acesso ao banco.

SQLite, arquivo unico, sem ORM. O volume aqui e de centenas a poucos milhares
de musicas e performances, e nesse tamanho um ORM so acrescenta camada.

Decisoes que valem explicar:

  - Disponibilidade e representada por flags separadas (playable, has_lyrics,
    has_reference) e nao por um estagio unico. O preparo nao e linear: a letra
    chega do LRCLIB em segundos, enquanto a separacao leva dezenas. Uma musica
    pode estar cantavel sem nota, ou com letra e sem instrumental.

  - performances guarda o caminho do contorno bruto de F0. E o que permite
    recalcular o historico inteiro quando os pesos do scoring mudarem, em vez
    de perder as notas antigas. Sem isso, cada recalibracao joga fora os dados.

  - content_hash e UNIQUE. A mesma musica vinda de duas fontes colapsa em uma
    entrada so, que e o que faz "qualquer fonte" funcionar sem sujar o catalogo.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import unicodedata
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1

# Copias de seguranca guardadas em <pasta do banco>/backup, uma por dia de uso
BACKUP_KEEP = 10
BACKUP_GLOB = "karaoke-[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9].db"

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS songs (
    id            INTEGER PRIMARY KEY,
    title         TEXT NOT NULL,
    artist        TEXT,
    duration_s    REAL,
    license       TEXT,
    provider      TEXT,
    external_id   TEXT,
    source_url    TEXT,
    content_hash  TEXT UNIQUE,
    acoustid      TEXT,
    mbid          TEXT,

    dir           TEXT,
    quality       TEXT DEFAULT 'fast',   -- fast | full
    playable      INTEGER DEFAULT 0,     -- instrumental pronto
    has_lyrics    INTEGER DEFAULT 0,
    has_reference INTEGER DEFAULT 0,     -- pode ser pontuada
    has_banner    INTEGER DEFAULT 0,

    difficulty    REAL,
    pitch_min     REAL,
    pitch_max     REAL,
    note_count    INTEGER,

    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_songs_title  ON songs(title);
CREATE INDEX IF NOT EXISTS idx_songs_ready  ON songs(playable, has_reference);

CREATE TABLE IF NOT EXISTS singers (
    id                INTEGER PRIMARY KEY,
    name              TEXT NOT NULL,
    normalized_name   TEXT NOT NULL UNIQUE,
    color             TEXT,
    default_transpose INTEGER DEFAULT 0,
    created_at        REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS singer_prefs (
    singer_id INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
    song_id   INTEGER NOT NULL REFERENCES songs(id)   ON DELETE CASCADE,
    transpose INTEGER DEFAULT 0,
    PRIMARY KEY (singer_id, song_id)
);

CREATE TABLE IF NOT EXISTS performances (
    id              INTEGER PRIMARY KEY,
    song_id         INTEGER NOT NULL REFERENCES songs(id)   ON DELETE CASCADE,
    singer_id       INTEGER NOT NULL REFERENCES singers(id) ON DELETE CASCADE,
    started_at      REAL NOT NULL,
    total           REAL,
    pitch           REAL,
    timing          REAL,
    stability       REAL,
    dynamics        REAL,
    coverage        REAL,
    octave_offset   INTEGER,
    time_offset     REAL,
    transpose       INTEGER DEFAULT 0,
    scoring_version INTEGER NOT NULL,
    contour_path    TEXT,
    bleed           REAL,
    rejected        INTEGER DEFAULT 0,
    reject_reason   TEXT
);
CREATE INDEX IF NOT EXISTS idx_perf_song   ON performances(song_id, total DESC);
CREATE INDEX IF NOT EXISTS idx_perf_singer ON performances(singer_id, started_at DESC);

CREATE TABLE IF NOT EXISTS jobs (
    id          INTEGER PRIMARY KEY,
    song_id     INTEGER REFERENCES songs(id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    priority    INTEGER NOT NULL DEFAULT 1,   -- 0 urgente .. 3 lote
    state       TEXT NOT NULL DEFAULT 'pending',
    depends_on  INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    attempts    INTEGER DEFAULT 0,
    max_attempts INTEGER DEFAULT 3,
    progress    REAL DEFAULT 0,
    error       TEXT,
    payload     TEXT,
    created_at  REAL NOT NULL,
    started_at  REAL,
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS idx_jobs_claim ON jobs(state, priority, created_at);
CREATE INDEX IF NOT EXISTS idx_jobs_song  ON jobs(song_id, state);

CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY,
    token      TEXT NOT NULL UNIQUE,
    label      TEXT,
    active     INTEGER DEFAULT 1,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS session_queue (
    id           INTEGER PRIMARY KEY,
    session_id   INTEGER REFERENCES sessions(id) ON DELETE CASCADE,
    song_id      INTEGER NOT NULL REFERENCES songs(id)   ON DELETE CASCADE,
    singer_id    INTEGER REFERENCES singers(id) ON DELETE SET NULL,
    position     INTEGER NOT NULL,
    state        TEXT NOT NULL DEFAULT 'waiting',  -- waiting|ready|singing|done|skipped
    requested_by TEXT,
    created_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_queue ON session_queue(session_id, state, position);

CREATE TABLE IF NOT EXISTS feedback (
    id         INTEGER PRIMARY KEY,
    session_id INTEGER REFERENCES sessions(id) ON DELETE SET NULL,
    name       TEXT NOT NULL DEFAULT '',             -- vazio: quem escreveu nao quis se identificar
    kind       TEXT NOT NULL DEFAULT 'comentario',   -- comentario | erro
    body       TEXT NOT NULL,
    uid        TEXT UNIQUE,                          -- do celular: mensagem reenviada nao entra duas vezes
    created_at REAL NOT NULL
);
"""


def normalize_name(name: str) -> str:
    """
    Chave de casamento de nomes de cantor.

    Sem isso, "Joao", "joao" e "Joao " viram tres pessoas diferentes no ranking,
    o que em festa acontece na primeira meia hora.
    """
    s = unicodedata.normalize("NFKD", name.strip().lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s)


class Database:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        # Colunas acrescentadas depois da v1 (banco existente nao e recriado)
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(session_queue)")}
        if "partner_id" not in cols:     # 10/12/2026: dupla (duas pessoas, dois microfones)
            self.conn.execute("ALTER TABLE session_queue ADD COLUMN partner_id INTEGER "
                              "REFERENCES singers(id) ON DELETE SET NULL")
            self.conn.commit()
        pcols = {r[1] for r in self.conn.execute("PRAGMA table_info(performances)")}
        if "difficulty" not in pcols:   # 11/12/2026: niveis de dificuldade; antes so havia o original
            self.conn.execute("ALTER TABLE performances ADD COLUMN difficulty TEXT "
                              "NOT NULL DEFAULT 'muito_dificil'")
            self.conn.commit()
        if "heard_speaker" not in pcols:   # 22/12/2026: o microfone ouviu a caixa; a nota vale, com uma marca
            self.conn.execute("ALTER TABLE performances ADD COLUMN heard_speaker INTEGER NOT NULL DEFAULT 0")
            self.conn.commit()
        cur = self.conn.execute("SELECT value FROM meta WHERE key='schema_version'")
        row = cur.fetchone()
        if row is None:
            self.conn.execute(
                "INSERT INTO meta(key,value) VALUES('schema_version',?)",
                (str(SCHEMA_VERSION),),
            )
            self.conn.commit()

    # -- infraestrutura -----------------------------------------------------

    def close(self) -> None:
        self.checkpoint("TRUNCATE")
        self.conn.close()

    def checkpoint(self, mode: str = "PASSIVE") -> bool:
        """
        Passa para o arquivo principal o que ainda esta so no -wal.

        O SQLite nao perde nada sem isto, mas quem copiar apenas o karaoke.db
        perde: em 22/12/2026 o .db sozinho tinha 84 notas e, junto com o -wal, 91.
        PASSIVE nao espera ninguem; TRUNCATE (ao fechar) tambem zera o -wal.
        """
        try:
            row = self.conn.execute(f"PRAGMA wal_checkpoint({mode})").fetchone()
        except sqlite3.Error:
            return False
        return row is not None and row[0] == 0

    def backup_daily(self, folder: str | Path | None = None, keep: int = BACKUP_KEEP) -> Path | None:
        """
        Copia o banco inteiro, uma vez por dia de uso, e guarda as ultimas `keep`.

        Usa a copia do proprio SQLite, consistente mesmo com o banco em uso.
        Devolve o arquivo criado, ou None se ja havia o de hoje ou se nao deu
        (sem espaco, sem permissao): falta de copia nunca impede a festa.
        """
        folder = Path(folder) if folder else Path(self.path).parent / "backup"
        dest = folder / time.strftime("karaoke-%Y-%m-%d.db")
        tmp = dest.with_suffix(".part")
        try:
            if dest.exists():
                return None
            folder.mkdir(parents=True, exist_ok=True)
            tmp.unlink(missing_ok=True)
            out = sqlite3.connect(str(tmp))
            try:
                self.conn.backup(out)
            finally:
                out.close()
            tmp.replace(dest)
            for old in sorted(folder.glob(BACKUP_GLOB))[:-keep]:
                old.unlink(missing_ok=True)
        except (OSError, sqlite3.Error):
            return None
        return dest

    def q(self, sql: str, *args: Any) -> list[sqlite3.Row]:
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql: str, *args: Any) -> sqlite3.Row | None:
        return self.conn.execute(sql, args).fetchone()

    def run(self, sql: str, *args: Any) -> sqlite3.Cursor:
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur

    # -- musicas ------------------------------------------------------------

    def upsert_song(self, **f: Any) -> tuple[int, bool]:
        """
        Insere ou recupera uma musica pelo content_hash.

        Devolve (song_id, criada). O segundo valor evita reprocessar material
        que ja esta na biblioteca, que e o caso comum quando alguem importa a
        mesma pasta duas vezes.
        """
        h = f.get("content_hash")
        if h:
            row = self.one("SELECT id FROM songs WHERE content_hash=?", h)
            if row:
                return int(row["id"]), False

        now = time.time()
        cols = {
            "title": f.get("title") or "Sem titulo",
            "artist": f.get("artist"),
            "duration_s": f.get("duration_s"),
            "license": f.get("license"),
            "provider": f.get("provider"),
            "external_id": f.get("external_id"),
            "source_url": f.get("source_url"),
            "content_hash": h,
            "dir": f.get("dir"),
            "created_at": now,
            "updated_at": now,
        }
        names = ",".join(cols)
        marks = ",".join("?" * len(cols))
        cur = self.run(f"INSERT INTO songs({names}) VALUES({marks})", *cols.values())
        return int(cur.lastrowid), True

    def mark_song(self, song_id: int, **flags: Any) -> None:
        if not flags:
            return
        flags["updated_at"] = time.time()
        sets = ",".join(f"{k}=?" for k in flags)
        self.run(f"UPDATE songs SET {sets} WHERE id=?", *flags.values(), song_id)

    def song(self, song_id: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM songs WHERE id=?", song_id)

    def catalog(self, ready_only: bool = False) -> list[sqlite3.Row]:
        sql = "SELECT * FROM songs"
        if ready_only:
            sql += " WHERE playable=1"
        return self.q(sql + " ORDER BY artist, title")

    # -- cantores -----------------------------------------------------------

    def get_or_create_singer(self, name: str, color: str | None = None) -> int:
        key = normalize_name(name)
        row = self.one("SELECT id FROM singers WHERE normalized_name=?", key)
        if row:
            return int(row["id"])
        cur = self.run(
            "INSERT INTO singers(name,normalized_name,color,created_at) VALUES(?,?,?,?)",
            name.strip(), key, color, time.time(),
        )
        return int(cur.lastrowid)

    def transpose_for(self, singer_id: int, song_id: int) -> int:
        """Preferencia por musica, caindo para a preferencia geral do cantor."""
        row = self.one(
            "SELECT transpose FROM singer_prefs WHERE singer_id=? AND song_id=?",
            singer_id, song_id,
        )
        if row is not None:
            return int(row["transpose"])
        row = self.one("SELECT default_transpose FROM singers WHERE id=?", singer_id)
        return int(row["default_transpose"]) if row else 0

    def set_transpose(self, singer_id: int, song_id: int, semitones: int) -> None:
        self.run(
            "INSERT INTO singer_prefs(singer_id,song_id,transpose) VALUES(?,?,?) "
            "ON CONFLICT(singer_id,song_id) DO UPDATE SET transpose=excluded.transpose",
            singer_id, song_id, semitones,
        )

    # -- performances -------------------------------------------------------

    def save_performance(
        self, song_id: int, singer_id: int, breakdown: dict[str, Any],
        contour_path: str | None = None, transpose: int = 0,
        bleed: float | None = None,
    ) -> int:
        # Quem cantou ja decidiu com mais dados (session.final: volume e nota). Sem a
        # decisao dele, vale o volume. A nota entra no ranking dos dois jeitos.
        heard = breakdown.get("heard_speaker")
        if heard is None:
            heard = bleed is not None and bleed > 0.6

        cur = self.run(
            "INSERT INTO performances("
            "song_id,singer_id,started_at,total,pitch,timing,stability,dynamics,"
            "coverage,octave_offset,time_offset,transpose,scoring_version,"
            "contour_path,bleed,heard_speaker) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            song_id, singer_id, time.time(),
            breakdown.get("total"), breakdown.get("pitch"), breakdown.get("timing"),
            breakdown.get("stability"), breakdown.get("dynamics"),
            breakdown.get("coverage"), breakdown.get("octave_offset"),
            breakdown.get("time_offset"), transpose, breakdown.get("version", 0),
            contour_path, bleed, int(bool(heard)),
        )
        if breakdown.get("difficulty"):
            self.run("UPDATE performances SET difficulty=? WHERE id=?",
                     str(breakdown["difficulty"]), int(cur.lastrowid))
        return int(cur.lastrowid)

    def ranking(self, song_id: int | None = None, limit: int = 20) -> list[sqlite3.Row]:
        """
        Melhor nota por cantor. Performances recusadas ficam de fora.

        Ranking por melhor nota e nao por media: em festa a pessoa canta uma vez
        bem e tres vezes de brincadeira, e a media pune quem se divertiu.
        """
        if song_id is None:
            return self.q(
                "SELECT s.name, MAX(p.total) AS best, COUNT(*) AS runs "
                "FROM performances p JOIN singers s ON s.id=p.singer_id "
                "WHERE p.rejected=0 GROUP BY p.singer_id "
                "ORDER BY best DESC LIMIT ?", limit)
        return self.q(
            "SELECT s.name, MAX(p.total) AS best, COUNT(*) AS runs "
            "FROM performances p JOIN singers s ON s.id=p.singer_id "
            "WHERE p.rejected=0 AND p.song_id=? GROUP BY p.singer_id "
            "ORDER BY best DESC LIMIT ?", song_id, limit)

    def performances_to_rescore(self, version: int) -> list[sqlite3.Row]:
        """Performances calculadas com versao antiga que ainda tem contorno salvo."""
        return self.q(
            "SELECT * FROM performances WHERE scoring_version < ? "
            "AND contour_path IS NOT NULL", version)
