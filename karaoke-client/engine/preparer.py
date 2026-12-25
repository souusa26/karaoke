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
import os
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


def package_dir(src: Path) -> Path:
    """Pasta do pacote desta musica: a mesma se ela ja foi preparada, senao uma
    livre. slug() corta em 60 letras e vira "musica" para nome sem letra latina,
    entao duas musicas podem cair no mesmo nome, e a segunda apagava a primeira."""
    base, free = slug(src.stem), None
    for n in range(1, 1000):
        d = OUT_ROOT / (base if n == 1 else f"{base}-{n}")
        if not d.exists():
            return free or d
        try:
            owner = json.loads((d / "meta.json").read_text(encoding="utf-8")).get("source")
        except (OSError, ValueError, AttributeError):
            owner = None
        if owner == src.name:
            return d
        if owner is None and not (d / "reference.npz").exists():
            free = free or d          # sobra de um preparo que nao terminou
    return free or OUT_ROOT / f"{base}-{int(src.stat().st_mtime)}"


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
        # letra e silabas usam a placa de video: um trabalho por vez, os
        # outros esperam "na fila" (o botao "Silabas em todas" pede dezenas)
        self._lyrics_gpu = threading.Lock()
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

    def lyrics_versions(self, pkg_dir: Path) -> list[dict]:
        """Letras que o LRCLIB tem para a musica, com quanto cada uma bate com
        a voz (lyrics.py --versions). Bloqueia: chame fora da interface. Na
        primeira vez transcreve a voz (alguns segundos na placa de video)."""
        proc = subprocess.run([str(SERVER_PY), "-u", str(LYRICS), str(pkg_dir), "--versions"],
                              cwd=str(LYRICS.parent), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=600,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for line in proc.stdout.splitlines():
            if line.startswith("VERSOES "):
                return json.loads(line[len("VERSOES "):])
        tail = [l for l in (proc.stdout + proc.stderr).splitlines() if l.strip()]
        raise RuntimeError(tail[-1][:300] if tail else f"código {proc.returncode}")

    def redo_lyrics(self, pkg_dir: Path, key: str, text: str | None = None,
                    lrclib_id: int | None = None, syllables: bool = False) -> None:
        """Refaz a letra de um pacote pronto, numa thread. text: letra colada
        pela pessoa (uma linha por linha); lrclib_id: versao do LRCLIB
        escolhida na lista; nenhum dos dois = busca de novo no LRCLIB.
        syllables: so mede o tempo de cada silaba da letra que ja existe
        (preenchimento silaba por silaba), sem mexer no resto.
        Nos dois casos os trechos cantados que ficarem sem letra sao
        transcritos. Estado em self.jobs[key]."""
        with self._lock:
            j = self.jobs.get(key)
            if j and j["state"] in ("pending", "running"):
                return
            stage = "medindo as sílabas" if syllables else "refazendo a letra"
            self.jobs[key] = {"state": "pending", "fraction": 0.0, "stage": "na fila: " + stage,
                              "error": "", "kind": "letra"}
        self.on_change()

        def run() -> None:
            import tempfile
            cmd = [str(SERVER_PY), "-u", str(LYRICS), str(pkg_dir)]
            tmp = None
            tail: deque[str] = deque(maxlen=12)
            self._lyrics_gpu.acquire()
            self._set(key, state="running", fraction=0.1, stage=stage)
            try:
                if syllables:
                    cmd += ["--syllables"]
                elif text is not None:
                    # mkstemp devolve o arquivo ABERTO. No Windows, arquivo aberto
                    # nao pode ser apagado: o unlink la embaixo falhava, a thread
                    # morria e a letra colada ficava "refazendo" para sempre.
                    fd, name = tempfile.mkstemp(suffix=".txt", prefix="letra-")
                    os.close(fd)
                    tmp = Path(name)
                    tmp.write_text(text, encoding="utf-8")
                    cmd += ["--text", str(tmp)]
                elif lrclib_id:
                    cmd += ["--lrclib-id", str(int(lrclib_id))]
                proc = subprocess.Popen(cmd, cwd=str(LYRICS.parent), stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                        errors="replace",
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                for line in proc.stdout:
                    if line.strip():
                        tail.append(line.strip())
                code = proc.wait()
            except Exception as e:     # qualquer falha vira "falhou", nunca espera sem fim
                code, tail = -1, deque([str(e)])
            finally:
                self._lyrics_gpu.release()
                if tmp:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass          # sobra no TEMP nao pode travar o estado
            if code == 0:
                self._set(key, state="done", fraction=1.0,
                          stage="sílabas prontas" if syllables else "letra pronta", registered=True)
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
            try:
                self._run(src)
            except Exception as e:     # um arquivo estranho nao para a fila inteira
                self._set(str(src), state="failed", error=f"{type(e).__name__}: {e}"[:300])

    def _set(self, key: str, **kv) -> None:
        with self._lock:
            self.jobs[key].update(kv)
        self.on_change()

    def _run(self, src: Path) -> None:
        key = str(src)
        out = package_dir(src)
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
