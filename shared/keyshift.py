"""Ajuste de tom (11/12/2026): sobe ou desce o instrumental em semitons sem
mudar a velocidade.

Metodo do librosa.effects.pitch_shift (vocoder de fase seguido de
reamostragem), escrito so com numpy e scipy para rodar no notebook, que nao
tem librosa. Acrescenta o travamento de fase por pico (Laroche e Dolson,
"identity phase locking"), que tira boa parte do som "de cano" do vocoder
simples em musica com acordes.

    estica o tempo por 2^(n/12) mantendo o tom  ->  reamostra de volta ao
    tamanho original  ->  mesmo andamento, tom n semitons acima

O resultado e guardado no pacote (pasta tom/) e reaproveitado na proxima vez.
"""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

N_FFT = 2048
HOP = 512
MAX_SEMITONES = 6
CACHE_DIR = "tom"
VERSION = 1


def _stft(y: np.ndarray) -> np.ndarray:
    win = np.hanning(N_FFT + 1)[:-1].astype(np.float32)
    pad = np.pad(y.astype(np.float32), (N_FFT // 2, N_FFT // 2 + HOP))
    n = 1 + (len(pad) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n)[:, None]
    out = np.empty((n, N_FFT // 2 + 1), dtype=np.complex64)
    for a in range(0, n, 4096):                     # em blocos: memoria contida
        out[a:a + 4096] = np.fft.rfft(pad[idx[a:a + 4096]] * win, axis=1)
    return out


def _istft(d: np.ndarray, length: int) -> np.ndarray:
    win = np.hanning(N_FFT + 1)[:-1].astype(np.float32)
    n = d.shape[0]
    total = N_FFT + HOP * (n - 1)
    y = np.zeros(total, dtype=np.float64)
    norm = np.zeros(total, dtype=np.float64)
    for a in range(0, n, 4096):
        frames = np.fft.irfft(d[a:a + 4096], n=N_FFT, axis=1) * win
        for i, f in enumerate(frames):
            s = (a + i) * HOP
            y[s:s + N_FFT] += f
            norm[s:s + N_FFT] += win * win
    y /= np.maximum(norm, 1e-8)
    y = y[N_FFT // 2:]
    if len(y) < length:
        y = np.pad(y, (0, length - len(y)))
    return y[:length].astype(np.float32)


def _phase_vocoder(d: np.ndarray, rate: float) -> np.ndarray:
    """Quadros reamostrados no tempo por `rate` (< 1 estica), com travamento
    de fase: cada bin segue a fase do pico espectral mais proximo."""
    n, bins = d.shape
    steps = np.arange(0, n - 1, rate)
    mag_all = np.abs(d)
    ang_all = np.angle(d)
    advance = np.linspace(0, np.pi * HOP, bins)
    out = np.empty((len(steps), bins), dtype=np.complex64)
    acc = ang_all[0].astype(np.float64)
    k = np.arange(bins)
    two_pi = 2 * np.pi
    for t, step in enumerate(steps):
        i = int(step)
        frac = step - i
        m0, m1 = mag_all[i], mag_all[i + 1]
        a0, a1 = ang_all[i], ang_all[i + 1]
        mag = (1 - frac) * m0 + frac * m1
        # picos (maximos locais) e a regiao de cada um: o bin segue o pico
        # mais proximo, mantendo a diferenca de fase que tinha na analise
        peak = np.flatnonzero((mag[1:-1] > mag[:-2]) & (mag[1:-1] >= mag[2:])) + 1
        if len(peak):
            edges = (peak[:-1] + peak[1:]) / 2
            owner = peak[np.searchsorted(edges, k)]
            phase = acc[owner] + (a0[k] - a0[owner])
        else:
            phase = acc
        out[t] = mag * np.exp(1j * phase)
        dp = a1 - a0 - advance
        dp -= two_pi * np.round(dp / two_pi)
        acc += advance + dp
    return out


def shift_channel(y: np.ndarray, semitones: float) -> np.ndarray:
    if not semitones:
        return y.astype(np.float32)
    rate = 2.0 ** (-semitones / 12.0)                 # < 1 para subir: estica antes
    stretched = _istft(_phase_vocoder(_stft(y), rate), int(round(len(y) / rate)))
    fr = Fraction(rate).limit_denominator(1000)        # erro de tom < 0,01 cent
    out = resample_poly(stretched, fr.numerator, fr.denominator)
    if len(out) < len(y):
        out = np.pad(out, (0, len(y) - len(out)))
    return out[:len(y)].astype(np.float32)


def pitch_shift(x: np.ndarray, semitones: int) -> np.ndarray:
    """x: (n, canais) float32. Mesmo tamanho, tom deslocado."""
    if not semitones:
        return x
    if abs(semitones) > MAX_SEMITONES:
        raise ValueError(f"tom fora da faixa (até {MAX_SEMITONES} semitons)")
    return np.stack([shift_channel(x[:, c], semitones) for c in range(x.shape[1])], axis=1)


def cache_path(pkg_dir: Path, name: str, semitones: int) -> Path:
    return Path(pkg_dir) / CACHE_DIR / f"{Path(name).stem}_{semitones:+d}_v{VERSION}.npy"


def shifted_cached(pkg_dir: Path, name: str, x: np.ndarray, semitones: int) -> np.ndarray:
    """Do cache do pacote, ou calculado agora e guardado (16 bits, como CD)."""
    if not semitones:
        return x
    p = cache_path(pkg_dir, name, semitones)
    try:
        y = np.load(p)
        if y.shape == x.shape:
            return y.astype(np.float32) / 32767.0
    except (OSError, ValueError):
        pass
    y = pitch_shift(x, semitones)
    try:
        p.parent.mkdir(exist_ok=True)
        tmp = p.with_suffix(".part.npy")
        np.save(tmp, np.round(np.clip(y, -1, 1) * 32767).astype(np.int16))
        tmp.replace(p)
    except OSError:
        pass
    return y
