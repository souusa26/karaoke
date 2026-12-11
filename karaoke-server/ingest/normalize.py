"""
ingest/normalize.py - Tudo vira o mesmo formato antes do pipeline.

Esta etapa e o que faz "qualquer fonte" funcionar de verdade. Sem ela, cada
provider entrega uma coisa (taxa de amostragem, canais, tags, qualidade) e a
biblioteca fica inconsistente. Com ela, um arquivo chamado track07.mp3 e uma
faixa em FLAC vinda de uma API chegam no Demucs exatamente iguais.

Saida canonica: WAV 44.1 kHz estereo. E a taxa que o resto do projeto assume,
do Demucs ao detector de altura no cliente.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SR = 44100
CHANNELS = 2
HASH_CHUNK = 1 << 20


class NormalizeError(RuntimeError):
    pass


@dataclass
class Normalized:
    path: Path                  # canonical.wav
    original: Path
    duration_s: float
    content_hash: str
    tags: dict[str, str]
    source_codec: str | None
    source_bitrate: int | None
    lossy: bool

    def quality_warning(self) -> str | None:
        """
        O Demucs foi treinado em audio full band. Fonte muito comprimida deixa
        residuo de voz audivel no instrumental, que e exatamente o que estraga
        karaoke. Vale avisar na importacao, nao depois de a pessoa cantar.
        """
        if self.lossy and (self.source_bitrate or 0) < 160_000:
            kb = (self.source_bitrate or 0) // 1000
            return f"fonte em {self.source_codec} {kb}kbps: o instrumental pode ficar sujo"
        return None


def _require(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise NormalizeError(f"{tool} nao encontrado no PATH")
    return path


def probe(src: Path) -> dict[str, Any]:
    out = subprocess.run(
        [_require("ffprobe"), "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(src)],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        raise NormalizeError(f"ffprobe recusou {src.name}: {out.stderr.strip()[:200]}")
    try:
        return json.loads(out.stdout)
    except json.JSONDecodeError as e:
        raise NormalizeError(f"saida do ffprobe ilegivel: {e}") from e


LOSSY = {"mp3", "aac", "opus", "vorbis", "wmav2", "wmav1", "ac3"}


def normalize(src: Path, dest_dir: Path) -> Normalized:
    """Valida, converte para o formato canonico e calcula o hash de conteudo."""
    if not src.is_file():
        raise NormalizeError(f"arquivo nao existe: {src}")

    info = probe(src)
    audio = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if audio is None:
        raise NormalizeError(f"{src.name} nao tem faixa de audio")

    fmt = info.get("format", {})
    try:
        duration = float(fmt.get("duration") or audio.get("duration") or 0.0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 1.0:
        raise NormalizeError(f"{src.name} tem duracao invalida ({duration:.2f}s)")

    codec = audio.get("codec_name")
    try:
        bitrate = int(fmt.get("bit_rate") or audio.get("bit_rate") or 0) or None
    except (TypeError, ValueError):
        bitrate = None

    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = dest_dir / "canonical.wav"
    run = subprocess.run(
        [_require("ffmpeg"), "-v", "error", "-y", "-i", str(src),
         "-vn", "-ac", str(CHANNELS), "-ar", str(SR),
         "-acodec", "pcm_s16le", str(out_path)],
        capture_output=True, text=True,
    )
    if run.returncode != 0 or not out_path.exists():
        raise NormalizeError(f"ffmpeg falhou em {src.name}: {run.stderr.strip()[:200]}")

    tags = {k.lower(): str(v) for k, v in (fmt.get("tags") or {}).items()}

    return Normalized(
        path=out_path,
        original=src,
        duration_s=duration,
        content_hash=hash_pcm(out_path),
        tags=tags,
        source_codec=codec,
        source_bitrate=bitrate,
        lossy=(codec or "").lower() in LOSSY,
    )


def hash_pcm(wav: Path) -> str:
    """
    Hash do PCM canonico.

    Pega reimportacao exata do mesmo arquivo, que e o caso comum de alguem
    varrer a mesma pasta duas vezes. NAO pega a mesma musica em formatos
    diferentes: o PCM de um MP3 e de um FLAC da mesma faixa nao e igual. Esse
    caso e do fingerprint acustico, em fingerprint.py.
    """
    h = hashlib.sha256()
    with wav.open("rb") as f:
        f.seek(44)   # pula o cabecalho RIFF, que carrega metadado variavel
        while chunk := f.read(HASH_CHUNK):
            h.update(chunk)
    return h.hexdigest()


def metadata_from_tags(tags: dict[str, str]) -> dict[str, str | None]:
    """Extrai titulo e artista das tags, quando existirem."""
    return {
        "title": tags.get("title") or None,
        "artist": tags.get("artist") or tags.get("album_artist") or None,
        "album": tags.get("album") or None,
        "year": (tags.get("date") or tags.get("year") or "")[:4] or None,
    }
