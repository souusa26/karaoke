"""Biblioteca, cantores, performances e fila em modo local.

O plano (FRONTEND.md, Fase 6) diz que a biblioteca e a primeira tela que
depende do servidor. O servidor ainda nao tem API HTTP: tem banco, fila de
jobs e providers, validados, mas sem FastAPI. Para o front nao esperar, o
cliente usa o MESMO db.py do servidor (karaoke-server/db.py, mesmo esquema)
num banco local. Quando a API existir, esta classe vira um cliente HTTP com
os mesmos metodos e as telas nao mudam.

Thread: a pagina dos convidados (aiohttp, outra thread) e a interface usam a
mesma instancia. Todo acesso passa por um lock.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import secrets
import string
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .paths import CLIENT_DIR

ROOT = CLIENT_DIR.parent
_spec = importlib.util.spec_from_file_location("server_db", ROOT / "karaoke-server" / "db.py")
server_db = importlib.util.module_from_spec(_spec)
sys.modules["server_db"] = server_db
_spec.loader.exec_module(server_db)

DB_PATH = CLIENT_DIR / "data" / "karaoke.db"
TRASH = ROOT / "lixeira"            # musica removida vai para ca, nao some
DEFAULT_ROOTS = [ROOT / "preparado", ROOT / "pacotes"]
MAX_PENDING_PER_SINGER = 3          # FRONTEND.md 7.8
SINGER_COLORS = ["#FF2D95", "#00E5FF", "#7B2FFF", "#FFB800", "#3DFF8A", "#FF7A2D"]
PACKAGE_FILES = ("instrumental.wav", "reference.npz", "notes.json")


def is_package(d: Path) -> bool:
    return all((d / f).exists() for f in PACKAGE_FILES)


def _session_code() -> str:
    # sem 0/O e 1/I: o codigo e lido de longe na TV
    alphabet = "".join(c for c in string.ascii_uppercase + string.digits if c not in "0O1I")
    return "".join(secrets.choice(alphabet) for _ in range(6))


_LSTAT: dict[str, tuple[float, dict]] = {}


def lyrics_status(d: Path) -> dict:
    """Quanto da voz tem letra (meta.json, gravado pelo lyrics.py v2).
    Pacote de antes da v2: {"version": 1} e nada mais medido."""
    p = d / "meta.json"
    try:
        mt = p.stat().st_mtime
    except OSError:
        return {}
    hit = _LSTAT.get(str(p))
    if hit and hit[0] == mt:
        return hit[1]
    try:
        ly = (json.loads(p.read_text(encoding="utf-8")) or {}).get("lyrics") or {}
    except (OSError, ValueError):
        ly = {}
    st = {"version": int(ly.get("version", 1)) if ly else 0,
          "source": ly.get("source", ""),
          "coverage": ly.get("coverage"),
          "gapsLeft": ly.get("gaps_left_s"),
          "transcribed": ly.get("transcribed_lines", 0)}
    _LSTAT[str(p)] = (mt, st)
    return st


class Library:
    def __init__(self, path: Path = DB_PATH, roots: list[Path] | None = None) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = server_db.Database(path)
        self.roots = [Path(r) for r in (roots or DEFAULT_ROOTS)]
        self.lock = threading.RLock()
        self.listeners: list = []          # chamados (sem argumentos) quando algo muda
        self._session = self._open_session()

    # ---- avisos -------------------------------------------------------------

    def changed(self) -> None:
        for fn in list(self.listeners):
            try:
                fn()
            except Exception:
                pass

    # ---- musicas ------------------------------------------------------------

    def scan(self) -> int:
        """Registra os pacotes preparados que estao nas pastas da biblioteca.
        Devolve quantas musicas novas entraram."""
        found: list[Path] = []
        for r in self.roots:
            if not r.is_dir():
                continue
            if is_package(r):
                found.append(r)
            found += [d for d in sorted(r.iterdir()) if d.is_dir() and is_package(d)]
        new = 0
        with self.lock:
            for d in found:
                new += self._register(d)
        if new:
            self.changed()
        return new

    def _register(self, d: Path) -> int:
        meta = {}
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        # A mesma origem preparada duas vezes vira uma entrada so
        key = meta.get("source") or str(d.resolve())
        h = "pkg:" + hashlib.sha1(key.encode("utf-8")).hexdigest()
        title = meta.get("title") or Path(meta.get("source") or d.name).stem
        sid, created = self.db.upsert_song(
            title=title, artist=meta.get("artist"), provider="local_package",
            external_id=str(d.resolve()), content_hash=h, dir=str(d.resolve()))
        lyrics = d / "lyrics.json"
        flags: dict[str, Any] = dict(playable=1, has_reference=1, has_lyrics=int(lyrics.exists()),
                                     has_banner=int((d / "banner.jpg").exists()),
                                     dir=str(d.resolve()), title=title, artist=meta.get("artist"))
        try:
            notes = json.loads((d / "notes.json").read_text(encoding="utf-8"))
            ms = [n["midi"] for n in notes]
            if ms:
                flags.update(note_count=len(ms), pitch_min=min(ms), pitch_max=max(ms),
                             difficulty=round(_difficulty(notes), 2))
                flags["duration_s"] = round(max(n["start"] + n["duration"] for n in notes), 1)
        except (OSError, ValueError, KeyError):
            pass
        try:
            import soundfile as sf
            flags["duration_s"] = round(sf.info(str(d / "instrumental.wav")).duration, 1)
        except Exception:
            pass
        self.db.mark_song(sid, **flags)
        return int(created)

    def songs(self, query: str = "") -> list[dict]:
        with self.lock:
            rows = self.db.catalog()
        # pasta apagada ou movida: some da lista (o historico continua no banco)
        out = [dict(r) for r in rows if r["playable"]
               and (not r["dir"] or is_package(Path(r["dir"])))]
        for s in out:
            s["lyrics_status"] = lyrics_status(Path(s["dir"])) if s["dir"] else {}
        if query.strip():
            q = server_db.normalize_name(query)
            out = [s for s in out
                   if q in server_db.normalize_name(f"{s['title']} {s['artist'] or ''}")]
        return out

    def rename_song(self, song_id: int, title: str, artist: str = "") -> dict:
        """Troca titulo e artista. Grava no banco e no meta.json do pacote (que
        a "Atualizar biblioteca" rele) e marca name_locked, para a letra
        refeita nao trocar o nome de volta. O PIN e conferido por quem chama."""
        title = " ".join(str(title or "").split())[:120]
        artist = " ".join(str(artist or "").split())[:120]
        if not title:
            raise ValueError("o nome da música não pode ficar vazio")
        s = self.song(song_id)
        if not s:
            raise ValueError("música não encontrada")
        if s.get("dir"):
            mp = Path(s["dir"]) / "meta.json"
            try:
                meta = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
            except (OSError, ValueError):
                meta = {}
            meta.update(title=title, artist=artist or None, name_locked=True)
            tmp = mp.with_suffix(".json.part")
            tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(mp)
        with self.lock:
            self.db.mark_song(song_id, title=title, artist=artist or None)
        self.changed()
        return {"title": title, "artist": artist}

    def trash_song(self, song_id: int, inbox: Path | None = None) -> Path:
        """Tira a musica da biblioteca: move a pasta do pacote (e o audio de
        origem, se estiver em musicas/) para lixeira/. Nada e apagado: o
        preparo custou tempo de GPU. Historico de notas fica no banco.
        Devolve a pasta na lixeira."""
        import shutil
        s = self.song(song_id)
        if not s or not s["dir"]:
            raise ValueError("música não encontrada")
        d = Path(s["dir"])
        TRASH.mkdir(parents=True, exist_ok=True)
        dest = TRASH / f"{d.name}-{time.strftime('%Y%m%d-%H%M%S')}"
        source = None
        try:
            source = json.loads((d / "meta.json").read_text(encoding="utf-8")).get("source")
        except (OSError, ValueError):
            pass
        shutil.move(str(d), str(dest))
        if inbox and source:
            for f in (inbox / Path(source).name, inbox / (Path(source).name + ".source.json")):
                if f.exists():
                    shutil.move(str(f), str(dest / f.name))
        with self.lock:
            self.db.mark_song(song_id, playable=0, dir=str(dest))
            self.db.run("UPDATE session_queue SET state='skipped' WHERE song_id=? AND state IN ('waiting','ready')",
                        song_id)
        self.changed()
        return dest

    def song(self, song_id: int) -> dict | None:
        with self.lock:
            r = self.db.song(song_id)
        return dict(r) if r else None

    def song_by_dir(self, d: Path) -> dict | None:
        with self.lock:
            r = self.db.one("SELECT * FROM songs WHERE dir=?", str(Path(d).resolve()))
        return dict(r) if r else None

    # ---- cantores -----------------------------------------------------------

    def singer_id(self, name: str) -> int:
        with self.lock:
            n = self.db.one("SELECT COUNT(*) c FROM singers")["c"]
            return self.db.get_or_create_singer(name, SINGER_COLORS[n % len(SINGER_COLORS)])

    def singers(self) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.db.q("SELECT * FROM singers ORDER BY name")]

    def suggest_singers(self, name: str, limit: int = 4) -> list[str]:
        """Casamento aproximado (7.8): 'joao' sugere 'João' e 'João Pedro'."""
        key = server_db.normalize_name(name)
        if not key:
            return []
        out = []
        for s in self.singers():
            k = s["normalized_name"]
            if k == key or k.startswith(key) or key.startswith(k) or _close(k, key):
                out.append(s["name"])
        return out[:limit]

    # ---- performances -------------------------------------------------------

    def save_performance(self, song_id: int, singer: str, result: dict) -> int:
        sid = self.singer_id(singer)
        with self.lock:
            pid = self.db.save_performance(
                song_id, sid, result, contour_path=result.get("saved_to"),
                bleed=result.get("bleed"))
            if result.get("rejected"):
                # a decisao do cliente (session.final: volume e nota) e a que vale
                reason = "; ".join(result.get("reject_reasons") or []) or "vazamento de caixa no microfone"
                self.db.run("UPDATE performances SET rejected=1, reject_reason=? WHERE id=?",
                            reason, pid)
        self.changed()
        return pid

    def best_before(self, song_id: int, singer: str, exclude_id: int) -> float | None:
        with self.lock:
            r = self.db.one(
                "SELECT MAX(p.total) b FROM performances p JOIN singers s ON s.id=p.singer_id "
                "WHERE p.song_id=? AND s.normalized_name=? AND p.rejected=0 AND p.id<>?",
                song_id, server_db.normalize_name(singer), exclude_id)
        return None if r is None or r["b"] is None else float(r["b"])

    def ranking(self, song_id: int | None = None, session_only: bool = False,
                limit: int = 50) -> list[dict]:
        """Melhor nota por cantor, recusadas fora (7.7)."""
        where, args = ["p.rejected=0"], []
        if song_id is not None:
            where.append("p.song_id=?"); args.append(song_id)
        if session_only:
            where.append("p.started_at>=?"); args.append(self._session["created_at"])
        sql = ("SELECT s.name, s.color, MAX(p.total) AS best, COUNT(*) AS runs, "
               "(SELECT so.title FROM performances p2 JOIN songs so ON so.id=p2.song_id "
               " WHERE p2.singer_id=p.singer_id AND p2.rejected=0 "
               + ("AND p2.song_id=? " if song_id is not None else "")
               + "ORDER BY p2.total DESC LIMIT 1) AS song, "
               "(SELECT p3.difficulty FROM performances p3 "
               " WHERE p3.singer_id=p.singer_id AND p3.rejected=0 "
               + ("AND p3.song_id=? " if song_id is not None else "")
               + "ORDER BY p3.total DESC LIMIT 1) AS difficulty "
               "FROM performances p JOIN singers s ON s.id=p.singer_id "
               f"WHERE {' AND '.join(where)} GROUP BY p.singer_id "
               "ORDER BY best DESC LIMIT ?")
        sub = [song_id, song_id] if song_id is not None else []
        with self.lock:
            rows = self.db.q(sql, *sub, *args, limit)
        return [dict(r) for r in rows]

    def reset_ranking(self) -> int:
        """Zera o ranking (Esta festa e Sempre). Nada e apagado: as notas viram
        "recusadas" com o motivo e a data, entao saem de todos os rankings e
        do "seu melhor", e ficam no banco para consulta. Devolve quantas."""
        reason = "ranking zerado em " + time.strftime("%d/%m/%Y %H:%M")
        with self.lock:
            cur = self.db.run("UPDATE performances SET rejected=1, reject_reason=? WHERE rejected=0",
                              reason)
        self.changed()
        return int(cur.rowcount)

    def rank_of(self, singer: str, session_only: bool = True) -> tuple[int, int]:
        """(posicao, total) do cantor no ranking geral da sessao. (0, n) se fora."""
        rk = self.ranking(session_only=session_only, limit=1000)
        key = server_db.normalize_name(singer)
        for i, r in enumerate(rk):
            if server_db.normalize_name(r["name"]) == key:
                return i + 1, len(rk)
        return 0, len(rk)

    def songs_with_runs(self) -> list[dict]:
        with self.lock:
            rows = self.db.q(
                "SELECT so.id, so.title, so.artist, COUNT(*) runs FROM performances p "
                "JOIN songs so ON so.id=p.song_id WHERE p.rejected=0 "
                "GROUP BY so.id ORDER BY so.title")
        return [dict(r) for r in rows]

    # ---- sessao e fila ------------------------------------------------------

    def _open_session(self) -> dict:
        """Uma sessao ativa por vez. Reabrir o app continua a festa."""
        with self.lock:
            r = self.db.one("SELECT * FROM sessions WHERE active=1 ORDER BY id DESC LIMIT 1")
            if r is None:
                self.db.run("INSERT INTO sessions(token,label,active,created_at) VALUES(?,?,1,?)",
                            _session_code(), "festa", time.time())
                r = self.db.one("SELECT * FROM sessions WHERE active=1 ORDER BY id DESC LIMIT 1")
        return dict(r)

    @property
    def session(self) -> dict:
        return dict(self._session)

    def new_session(self) -> dict:
        with self.lock:
            self.db.run("UPDATE sessions SET active=0 WHERE active=1")
            self._session = None
            self._session = self._open_session()
        self.changed()
        return self.session

    def queue(self, include_done: bool = False) -> list[dict]:
        states = ("waiting", "ready", "singing") + (("done", "skipped") if include_done else ())
        marks = ",".join("?" * len(states))
        with self.lock:
            rows = self.db.q(
                "SELECT q.id, q.position, q.state, q.requested_by, q.song_id, "
                "s.name AS singer, s.color, p.name AS partner, p.color AS partner_color, "
                "so.title, so.artist, so.playable, so.has_lyrics, so.dir "
                "FROM session_queue q LEFT JOIN singers s ON s.id=q.singer_id "
                "LEFT JOIN singers p ON p.id=q.partner_id "
                "JOIN songs so ON so.id=q.song_id "
                f"WHERE q.session_id=? AND q.state IN ({marks}) ORDER BY q.position",
                self._session["id"], *states)
        return [dict(r) for r in rows]

    def enqueue(self, singer: str, song_id: int, requested_by: str = "notebook",
                partner: str = "") -> dict:
        """Poe na fila. Erro em texto (ValueError) se passar do limite.
        partner: segunda pessoa (dupla), ou vazio."""
        if not singer.strip():
            raise ValueError("diga o nome de quem vai cantar")
        if partner.strip() and server_db.normalize_name(partner) == server_db.normalize_name(singer):
            raise ValueError("na dupla, as duas pessoas precisam ter nomes diferentes")
        pid = self.singer_id(partner) if partner.strip() else None
        if self.song(song_id) is None:
            raise ValueError("música não encontrada")
        sid = self.singer_id(singer)
        with self.lock:
            pend = self.db.one(
                "SELECT COUNT(*) c FROM session_queue WHERE session_id=? AND singer_id=? "
                "AND state IN ('waiting','ready')", self._session["id"], sid)["c"]
            if requested_by == "convidado" and pend >= MAX_PENDING_PER_SINGER:
                raise ValueError(f"no máximo {MAX_PENDING_PER_SINGER} músicas pendentes por pessoa")
            pos = self.db.one("SELECT COALESCE(MAX(position),0)+1 p FROM session_queue "
                              "WHERE session_id=?", self._session["id"])["p"]
            cur = self.db.run(
                "INSERT INTO session_queue(session_id,song_id,singer_id,position,state,"
                "requested_by,created_at,partner_id) VALUES(?,?,?,?,?,?,?,?)",
                self._session["id"], song_id, sid, pos, "waiting", requested_by, time.time(), pid)
        self.changed()
        return {"id": int(cur.lastrowid), "position": pos}

    def set_queue_state(self, item_id: int, state: str) -> None:
        with self.lock:
            self.db.run("UPDATE session_queue SET state=? WHERE id=?", state, item_id)
        self.changed()

    def remove(self, item_id: int) -> None:
        self.set_queue_state(item_id, "skipped")

    def move(self, item_id: int, to_index: int) -> None:
        """Reordena: o item vai para a posicao to_index (0 = proximo)."""
        with self.lock:
            items = [q["id"] for q in self.queue() if q["state"] != "singing"]
            if item_id not in items:
                return
            items.remove(item_id)
            items.insert(max(0, min(to_index, len(items))), item_id)
            for i, qid in enumerate(items):
                self.db.run("UPDATE session_queue SET position=? WHERE id=?", i + 1, qid)
        self.changed()

    def next_item(self) -> dict | None:
        for q in self.queue():
            if q["state"] in ("waiting", "ready") and q["playable"]:
                return q
        return None

    def my_queue(self, singer: str) -> list[dict]:
        key = server_db.normalize_name(singer)
        items = self.queue(include_done=True)
        out = []
        ahead = 0
        for q in items:
            mine = any(n and server_db.normalize_name(n) == key for n in (q["singer"], q.get("partner")))
            if mine:
                out.append({**q, "ahead": ahead if q["state"] in ("waiting", "ready") else 0})
            if q["state"] in ("waiting", "ready", "singing"):
                ahead += 1
        return out


def _difficulty(notes: list[dict]) -> float:
    """Extensao vocal em semitons, do percentil 2 ao 98 das notas.

    E um fato medido, nao uma nota de dificuldade inventada: a tela traduz
    em faixas (ate 12 facil, ate 18 media, acima dificil). A coluna
    difficulty do banco guarda esse numero."""
    ms = sorted(n["midi"] for n in notes)
    if len(ms) < 2:
        return 0.0
    return ms[max(0, int(len(ms) * 0.98) - 1)] - ms[int(len(ms) * 0.02)]


def _close(a: str, b: str) -> bool:
    """Distancia de edicao <= 1 para nomes de 4 letras ou mais."""
    if min(len(a), len(b)) < 4 or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    if len(a) > len(b):
        a, b = b, a
    for i in range(len(b)):
        if b[:i] + b[i + 1:] == a:
            return True
    return False
