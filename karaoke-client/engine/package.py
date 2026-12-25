"""Pacote de musica preparado pelo servidor (hoje, pelo prepare.py).

Conteudo da pasta, contrato validado na fatia vertical:
    instrumental.wav   playback
    vocals.wav         guia vocal (opcional)
    reference.npz      hop, midi, rms da voz original
    playback_pitch.npy altura do instrumental na grade da referencia (anti-
                       vazamento). Gerado pelo prepare.py; se faltar, o
                       cliente calcula uma vez (~5 s) e guarda na pasta
    notes.json         notas segmentadas: start, end, midi
    loudness.json      altura em LUFS e pico do instrumental (volume nivelado);
                       se faltar, o cliente mede uma vez e guarda
    meta.json          origem e modelos usados

Tudo e carregado e reamostrado ANTES de tocar (FRONTEND.md 8: inicio
instantaneo, nada de streaming progressivo).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from math import gcd
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from . import paths  # noqa: F401
import keyshift
import loudness
import yin
from scoring import Note, PitchTrack, drop_weak_voice, segment_notes


@dataclass
class SongPackage:
    path: Path
    title: str
    artist: str
    samplerate: int              # taxa do audio abaixo, ja na do dispositivo
    instrumental: np.ndarray     # (n, canais) float32
    guide: np.ndarray | None     # (n, canais) float32
    reference: PitchTrack
    notes: list[Note]
    playback_env: np.ndarray     # energia do instrumental na grade da referencia
    playback_midi: np.ndarray | None = None  # altura do instrumental, mesma grade
    lyrics: dict | None = None   # lyrics.json (lyrics.py), ou None
    gain: float = 1.0            # volume nivelado ja aplicado ao instrumental e a guia
    semitones: int = 0           # ajuste de tom ja aplicado ao audio, as notas e a referencia
    named: bool = False          # titulo veio do meta.json, e nao do nome do arquivo

    @property
    def duration(self) -> float:
        return len(self.instrumental) / self.samplerate


def _title_from_source(source: str) -> tuple[str, str]:
    """Sem metadados de catalogo ainda (Fase 6). Limpa o nome do arquivo."""
    stem = Path(source).stem
    stem = re.sub(r"[-_.]?(\d{2,3}-?)?(ytshorts|savetube|me|128|320)\b.*$", "", stem, flags=re.I)
    words = re.split(r"[-_]+", stem)
    title = " ".join(w for w in words if w).strip()
    return (title[:1].upper() + title[1:]) if title else "Música sem título", ""


def _resample(x: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    if sr_from == sr_to:
        return x
    g = gcd(sr_from, sr_to)
    return resample_poly(x, sr_to // g, sr_from // g, axis=0).astype(np.float32)


def _envelope(mono: np.ndarray, sr: int, hop_s: float, n: int) -> np.ndarray:
    """RMS do instrumental por quadro da referencia, para o anti-fraude."""
    hop = int(round(hop_s * sr))
    usable = min(n, len(mono) // hop)
    frames = mono[: usable * hop].astype(np.float64).reshape(usable, hop)
    out = np.zeros(n)
    out[:usable] = np.sqrt(np.mean(frames ** 2, axis=1))
    return out


def playback_pitch(path: Path, inst: np.ndarray, sr: int, hop: float, n: int) -> np.ndarray | None:
    """Altura do instrumental, do cache do pacote ou calculada e guardada."""
    cache = path / "playback_pitch.npy"
    m = None
    if cache.exists():
        try:
            m = np.load(cache)
        except (OSError, ValueError):
            m = None
    if m is None:
        m = yin.track(inst, sr, hop_s=hop)
        try:
            np.save(cache, m)
        except OSError:
            pass        # pasta so de leitura: calcula de novo na proxima
    out = np.full(n, np.nan)
    k = min(n, len(m))
    out[:k] = m[:k]
    return out


def load(path: Path, samplerate: int, semitones: int = 0) -> SongPackage:
    """semitones: ajuste de tom (shared/keyshift.py). Muda o audio e, junto, a
    referencia e as notas, para a nota continuar justa no tom novo."""
    path = Path(path)
    semitones = int(semitones)
    for name in ("instrumental.wav", "reference.npz", "notes.json"):
        if not (path / name).exists():
            raise FileNotFoundError(f"pacote incompleto: falta {name} em {path}")

    inst, sr = sf.read(str(path / "instrumental.wav"), dtype="float32", always_2d=True)
    guide = None
    if (path / "vocals.wav").exists():
        g, gsr = sf.read(str(path / "vocals.wav"), dtype="float32", always_2d=True)
        if gsr == sr:
            g2 = np.zeros_like(inst)
            n = min(len(g), len(inst))
            g2[:n] = g[:n, : inst.shape[1]]
            guide = g2

    ref = np.load(path / "reference.npz")
    track = PitchTrack(float(ref["hop"]), ref["midi"] + semitones, ref["rms"])
    # instrumento vazado na trilha de voz nao vira nota (scoring.drop_weak_voice);
    # as notas sao refeitas da referencia limpa, o que vale tambem para pacotes antigos
    track = drop_weak_voice(track)
    notes = segment_notes(track)

    meta = {}
    if (path / "meta.json").exists():
        meta = json.loads((path / "meta.json").read_text(encoding="utf-8"))
    title, artist = meta.get("title"), meta.get("artist") or ""
    named = bool(title)
    if not named:
        title, artist = _title_from_source(meta.get("source", path.name))

    pb_midi = playback_pitch(path, inst, sr, track.hop, len(track.midi))
    if semitones:
        # a altura do instrumental e medida no original e deslocada junto
        pb_midi = pb_midi + semitones if pb_midi is not None else None
        inst = keyshift.shifted_cached(path, "instrumental.wav", inst, semitones)
        if guide is not None:
            guide = keyshift.shifted_cached(path, "vocals.wav", guide, semitones)

    env = _envelope(inst.mean(axis=1), sr, track.hop, len(track.rms))

    # volume nivelado: mesmo fator no instrumental e na guia (a proporcao entre
    # os dois continua a dos controles). O anti-fraude usa o env de antes.
    gain = loudness.gain_from(loudness.for_package(path, inst, sr))   # medida do original
    if gain != 1.0:
        inst = inst * np.float32(gain)
        if guide is not None:
            guide = guide * np.float32(gain)

    lyrics = None
    if (path / "lyrics.json").exists():
        try:
            lyrics = json.loads((path / "lyrics.json").read_text(encoding="utf-8"))
        except ValueError:
            lyrics = None      # letra corrompida nao impede de cantar

    return SongPackage(
        path=path, title=title, artist=artist, samplerate=samplerate,
        instrumental=_resample(inst, sr, samplerate),
        guide=_resample(guide, sr, samplerate) if guide is not None else None,
        reference=track, notes=notes, playback_env=env, lyrics=lyrics,
        playback_midi=pb_midi, gain=gain, semitones=semitones, named=named,
    )
