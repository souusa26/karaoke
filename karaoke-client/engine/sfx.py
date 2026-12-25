"""Sons do fim da musica (11/12/2026), gerados aqui: nenhum arquivo de som de
terceiros (direito autoral) e nada para baixar.

Cada vinheta comeca com um rufar de caixa (ROLL_S) que cresce enquanto a
nota conta na tela; quando a nota trava entra o prato, e depois a vinheta da
faixa da nota:
    alto   fanfarra (arpejo e acorde de metais sintetizados) e aplausos
    medio  arpejo curto e aplausos mais baixos
    baixo  dois toques suaves de sino, sem aplauso

Os WAV ficam em data/sfx/ (fora do Git) e sao refeitos se a versao mudar.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

SR = 44100
VERSION = 2
ROLL_S = 2.4            # rufar: a tela conta a nota nesse tempo (ResultScreen)
NAMES = ("alto", "medio", "baixo")


def _midi_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def _brass(f: float, dur: float) -> np.ndarray:
    """Nota de metal: harmonicos com brilho que abre no ataque."""
    t = np.arange(int(dur * SR)) / SR
    y = np.zeros_like(t)
    bright = 1 - np.exp(-t / 0.05)
    for h in range(1, 9):
        y += (0.6 ** (h - 1)) * (0.4 + 0.6 * bright ** (h / 3)) * np.sin(2 * np.pi * f * h * t)
    env = np.minimum(1, t / 0.02) * np.exp(-t / (dur * 0.9))
    tail = np.minimum(1, (dur - t) / 0.05)
    return y * env * tail


def _bell(f: float, dur: float) -> np.ndarray:
    t = np.arange(int(dur * SR)) / SR
    y = (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * f * 2.76 * t) * np.exp(-t / 0.15))
    return y * np.minimum(1, t / 0.005) * np.exp(-t / 0.5)


def _applause(dur: float, rate: float, rng: np.random.Generator) -> np.ndarray:
    """Muitas palmas: rajadas curtas de ruido filtrado, em tempos aleatorios,
    cada uma num ponto do estereo."""
    n = int(dur * SR)
    out = np.zeros((n, 2))
    k = rng.poisson(rate * dur)
    clap_len = int(0.012 * SR)
    tt = np.arange(clap_len) / SR
    for _ in range(k):
        s = int(rng.uniform(0, n - clap_len))
        burst = rng.standard_normal(clap_len) * np.exp(-tt / rng.uniform(0.002, 0.006))
        burst = np.diff(burst, prepend=0.0)              # tira o grave: palma, nao tambor
        pan = rng.uniform(0.15, 0.85)
        amp = rng.uniform(0.3, 1.0)
        out[s:s + clap_len, 0] += burst * amp * (1 - pan)
        out[s:s + clap_len, 1] += burst * amp * pan
    t = np.arange(n) / SR
    env = np.minimum(1, t / 0.4) * np.minimum(1, (dur - t) / 0.9)
    return out * env[:, None]


def _snare_hit(rng: np.random.Generator, amp: float) -> np.ndarray:
    """Toque de caixa: ruido com a esteira (agudo) e um corpo curto em 190 Hz."""
    n = int(0.09 * SR)
    t = np.arange(n) / SR
    noise = np.diff(rng.standard_normal(n), prepend=0.0) * np.exp(-t / 0.035)
    body = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.02)
    return (0.8 * noise + 0.5 * body) * amp


def _roll(dur: float, rng: np.random.Generator) -> np.ndarray:
    """Rufar: toques rapidos e um pouco irregulares, crescendo ate o fim."""
    out = np.zeros((int(dur * SR) + int(0.1 * SR), 2))
    t = 0.0
    while t < dur:
        k = t / dur
        amp = (0.15 + 0.85 * k ** 1.6) * rng.uniform(0.75, 1.0)
        hit = _snare_hit(rng, amp)
        pan = 0.5 + rng.uniform(-0.08, 0.08)
        s = int(t * SR)
        out[s:s + len(hit), 0] += hit * (1 - pan)
        out[s:s + len(hit), 1] += hit * pan
        t += 1 / rng.uniform(22, 26)           # cerca de 24 toques por segundo
    return out


def _crash(rng: np.random.Generator) -> np.ndarray:
    """Prato: ruido agudo com cauda longa, mais um bumbo no mesmo instante."""
    n = int(1.6 * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal((n, 2))
    hi = noise - np.roll(noise, 1, axis=0)          # tira o grave
    crash = hi * (np.exp(-t / 0.5) * np.minimum(1, t / 0.002))[:, None] * 0.7
    kick = (np.sin(2 * np.pi * (55 + 90 * np.exp(-t / 0.03)) * t) * np.exp(-t / 0.18))[:, None]
    return crash + kick * 0.9


def _place(dst: np.ndarray, src: np.ndarray, at_s: float, gain: float = 1.0) -> None:
    s = int(at_s * SR)
    src = src if src.ndim == 2 else np.stack([src, src], axis=1)
    e = min(len(dst), s + len(src))
    dst[s:e] += src[: e - s] * gain


def render(name: str, seed: int = 7) -> np.ndarray:
    """Rufar de ROLL_S segundos, prato, e a vinheta da faixa da nota."""
    rng = np.random.default_rng(seed)
    tail = _tail(name, rng)
    out = np.zeros((int((ROLL_S + 0.05) * SR) + len(tail), 2))
    _place(out, _roll(ROLL_S, rng), 0.0, 0.9)
    _place(out, _crash(rng), ROLL_S, 0.6 if name != "baixo" else 0.35)
    _place(out, tail, ROLL_S + 0.05, 1.0)
    peak = float(np.max(np.abs(out))) or 1.0
    return (out / peak * 0.5).astype(np.float32)        # pico em -6 dB: vinheta, nao susto


def _tail(name: str, rng: np.random.Generator) -> np.ndarray:
    if name == "alto":
        out = np.zeros((int(3.6 * SR), 2))
        for i, m in enumerate((60, 64, 67)):                 # do, mi, sol
            _place(out, _brass(_midi_hz(m), 0.16), 0.13 * i, 0.5)
        for m in (60, 64, 67, 72):                           # acorde final
            _place(out, _brass(_midi_hz(m), 1.1), 0.39, 0.3)
        _place(out, _applause(3.0, 55, rng), 0.55, 0.5)
    elif name == "medio":
        out = np.zeros((int(2.6 * SR), 2))
        for i, m in enumerate((67, 72)):
            _place(out, _brass(_midi_hz(m), 0.18 if i == 0 else 0.7), 0.15 * i, 0.4)
        _place(out, _applause(2.0, 30, rng), 0.4, 0.35)
    else:
        out = np.zeros((int(1.4 * SR), 2))
        _place(out, _bell(_midi_hz(79), 1.0), 0.0, 0.4)
        _place(out, _bell(_midi_hz(84), 1.0), 0.22, 0.4)
    return out


def ensure(folder: Path) -> dict[str, Path]:
    """Gera os WAV que faltam e devolve {nome: caminho}."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("fim-*-v*.wav"):          # versoes antigas dos sons
        if not old.name.endswith(f"-v{VERSION}.wav"):
            try:
                old.unlink()
            except OSError:
                pass
    out = {}
    for name in NAMES:
        p = folder / f"fim-{name}-v{VERSION}.wav"
        if not p.exists():
            sf.write(str(p), render(name), SR, subtype="PCM_16")
        out[name] = p
    return out


def band(total: float) -> str:
    return "alto" if total >= 75 else "medio" if total >= 50 else "baixo"
