"""Preparo de musicas em modo local.

No desenho final quem prepara e o servidor (GPU, fila de jobs). Enquanto a
API nao existe, se esta maquina tiver o ambiente do servidor
(E:\\karaoke\\.venv-server), o cliente chama o mesmo prepare.py da fatia num
processo separado, uma musica por vez (a GPU nao divide bem).

Progresso por etapa, lido da saida do prepare.py. Sao marcos, nao
porcentagem medida: separacao e a etapa longa.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import unicodedata
from collections import deque
from pathlib import Path

from .paths import CLIENT_DIR

ROOT = CLIENT_DIR.parent
SERVER_PY = ROOT / ".venv-server" / "Scripts" / "python.exe"
PREPARE = ROOT / "karaoke-slice" / "prepare.py"
LYRICS = ROOT / "karaoke-slice" / "lyrics.py"
INBOX = ROOT / "musicas"
OUT_ROOT = ROOT / "pacotes"
AUDIO_EXT = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".opus", ".aac", ".wma"}

# marco na saida -> fracao concluida
STAGES = [
    ("[demucs]", 0.05, "separando voz e instrumental"),
    ("[crepe]", 0.55, "medindo a melodia"),
    ("notas,", 0.85, "procurando a letra"),
    ("letra", 0.9, "sincronizando a letra"),
    ("pronto em", 1.0, "pronta"),
]


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60] or "musica"


def source_info(src: Path) -> dict:
    """Metadados gravados pelo downloader ao lado do audio (.source.json)."""
    try:
        return json.loads(src.with_name(src.name + ".source.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def available() -> bool:
    return SERVER_PY.exists() and PREPARE.exists()


class Preparer:
    def __init__(self, on_change) -> None:
        self.on_change = on_change          # chamado de outra thread
        self.jobs: dict[str, dict] = {}     # caminho do audio -> estado
        self._queue: deque[Path] = deque()
        self._lock = threading.Lock()
        self._running = False

    def pending_sources(self, known_sources: set[str]) -> list[Path]:
        """Arquivos de audio na pasta musicas/ que ainda nao viraram pacote."""
        if not INBOX.is_dir():
            return []
        return [p for p in sorted(INBOX.iterdir())
                if p.suffix.lower() in AUDIO_EXT and p.name not in known_sources]

    def submit(self, src: Path) -> None:
        key = str(src)
        with self._lock:
            j = self.jobs.get(key)
            if j and j["state"] in ("pending", "running"):
                return
            self.jobs[key] = {"state": "pending", "fraction": 0.0, "stage": "na fila", "error": ""}
            self._queue.append(src)
            start = not self._running
            self._running = True
        self.on_change()
        if start:
            threading.Thread(target=self._worker, daemon=True).start()

    def redo_lyrics(self, pkg_dir: Path, key: str, text: str | None = None) -> None:
        """Refaz a letra de um pacote pronto, numa thread. text: letra colada
        pela pessoa (uma linha por linha); None = busca de novo no LRCLIB.
        Nos dois casos os trechos cantados que ficarem sem letra sao
        transcritos. Estado em self.jobs[key]."""
        with self._lock:
            j = self.jobs.get(key)
            if j and j["state"] in ("pending", "running"):
                return
            self.jobs[key] = {"state": "running", "fraction": 0.1, "stage": "refazendo a letra",
                              "error": "", "kind": "letra"}
        self.on_change()

        def run() -> None:
            import tempfile
            cmd = [str(SERVER_PY), "-u", str(LYRICS), str(pkg_dir)]
            tmp = None
            if text is not None:
                tmp = Path(tempfile.mkstemp(suffix=".txt", prefix="letra-")[1])
                tmp.write_text(text, encoding="utf-8")
                cmd += ["--text", str(tmp)]
            tail: deque[str] = deque(maxlen=12)
            try:
                proc = subprocess.Popen(cmd, cwd=str(LYRICS.parent), stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                        errors="replace",
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                for line in proc.stdout:
                    if line.strip():
                        tail.append(line.strip())
                code = proc.wait()
            except OSError as e:
                code, tail = -1, deque([str(e)])
            finally:
                if tmp:
                    tmp.unlink(missing_ok=True)
            if code == 0:
                self._set(key, state="done", fraction=1.0, stage="letra pronta", registered=True)
            else:
                last = next((l for l in reversed(tail) if "Error" in l or "erro" in l.lower()),
                            tail[-1] if tail else f"código {code}")
                self._set(key, state="failed", error=last[:300], registered=True)

        threading.Thread(target=run, daemon=True, name="letra").start()

    def _worker(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self._running = False
                    return
                src = self._queue.popleft()
            self._run(src)

    def _set(self, key: str, **kv) -> None:
        with self._lock:
            self.jobs[key].update(kv)
        self.on_change()

    def _run(self, src: Path) -> None:
        key = str(src)
        out = OUT_ROOT / slug(src.stem)
        self._set(key, state="running", stage="começando", fraction=0.02)
        tail: deque[str] = deque(maxlen=12)
        cmd = [str(SERVER_PY), "-u", str(PREPARE), str(src), "--out", str(out)]
        # Baixada pelo app: artista e titulo da fonte, melhores que o nome do
        # arquivo para achar a letra
        info = source_info(src)
        if info.get("artist"):
            cmd += ["--artist", info["artist"]]
        if info.get("title"):
            cmd += ["--title", info["title"]]
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(PREPARE.parent), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for line in proc.stdout:
                line = line.strip()
                if line:
                    tail.append(line)
                for mark, frac, label in STAGES:
                    if mark in line and frac > self.jobs[key]["fraction"]:
                        self._set(key, fraction=frac, stage=label)
            code = proc.wait()
        except OSError as e:
            self._set(key, state="failed", error=str(e))
            return
        if code != 0:
            last = next((l for l in reversed(tail) if "Error" in l or "erro" in l.lower()),
                        tail[-1] if tail else f"código {code}")
            self._set(key, state="failed", error=last[:300])
        else:
            self._set(key, state="done", fraction=1.0, stage="pronta", out=str(out))
