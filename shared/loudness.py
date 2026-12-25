"""Volume nivelado entre musicas (11/12/2026).

Mede a altura percebida do instrumental pelo padrao ITU-R BS.1770 (LUFS: filtro
K e portas de -70 LUFS e -10 LU, o mesmo usado por radio e streaming) e
devolve o ganho que leva a musica ao alvo. Sem dependencia nova: os dois
filtros do padrao sao biquads calculados aqui (iguais aos da norma a 48 kHz).

O resultado fica em loudness.json no pacote, calculado uma vez. Pacotes
antigos ganham o arquivo na primeira vez que tocam; nada precisa ser
preparado de novo. O ganho nunca passa do que a musica aguenta sem estourar
(pico em PEAK_CEIL) e fica entre -MAX_CUT_DB e +MAX_BOOST_DB.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from scipy.signal import lfilter

VERSION = 1
TARGET_LUFS = -14.0     # alvo do instrumental. Biblioteca em 11/12/2026: mediana -13,3,
                        # de -18,1 a -11,6 (6,5 dB); com o alvo, 2,1 dB (dois sem folga de pico)
PEAK_CEIL = 0.97        # pico maximo depois do ganho (sem estourar)
MAX_BOOST_DB = 9.0
MAX_CUT_DB = 12.0
CACHE = "loudness.json"


def _biquads(sr: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """Filtro K do BS.1770: prateleira alta (+4 dB) e passa-altas (~38 Hz).

    Forma de Brecht De Man / Mansbridge: a 48 kHz reproduz os coeficientes
    publicados na norma; em outras taxas, o mesmo filtro analogico."""
    out = []
    g, q, fc = 3.999843853973347, 0.7071752369554196, 1681.974450955533
    k = np.tan(np.pi * fc / sr)
    vh = 10 ** (g / 20)
    vb = vh ** 0.4996667741545416
    a0 = 1 + k / q + k * k
    b = np.array([vh + vb * k / q + k * k, 2 * (k * k - vh), vh - vb * k / q + k * k]) / a0
    a = np.array([1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0])
    out.append((b, a))
    q, fc = 0.5003270373238773, 38.13547087602444
    k = np.tan(np.pi * fc / sr)
    a0 = 1 + k / q + k * k
    out.append((np.array([1.0, -2.0, 1.0]),
                np.array([1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0])))
    return out


def integrated_lufs(x: np.ndarray, sr: int) -> float:
    """Altura integrada em LUFS. x: (n,) ou (n, canais). -inf se for silencio."""
    x = np.asarray(x, dtype=np.float64)
    if x.ndim == 1:
        x = x[:, None]
    for b, a in _biquads(sr):
        x = lfilter(b, a, x, axis=0)
    block, step = int(0.4 * sr), int(0.1 * sr)          # 400 ms, 75% de sobreposicao
    if len(x) < block:
        return float("-inf")
    starts = np.arange(0, len(x) - block + 1, step)
    sq = np.cumsum(np.vstack([np.zeros((1, x.shape[1])), x ** 2]), axis=0)
    z = (sq[starts + block] - sq[starts]) / block       # media quadratica por bloco e canal
    zsum = z.sum(axis=1)                                # pesos 1 (esquerdo/direito)
    with np.errstate(divide="ignore"):
        lk = -0.691 + 10 * np.log10(zsum)
    keep = lk > -70.0
    if not keep.any():
        return float("-inf")
    rel = -0.691 + 10 * np.log10(zsum[keep].mean()) - 10.0
    keep &= lk > rel
    if not keep.any():
        return float("-inf")
    return float(-0.691 + 10 * np.log10(zsum[keep].mean()))


def measure(x: np.ndarray, sr: int) -> dict:
    return {"version": VERSION, "lufs": round(integrated_lufs(x, sr), 2),
            "peak": round(float(np.max(np.abs(x))) if len(x) else 0.0, 4)}


def gain_from(m: dict, target: float = TARGET_LUFS) -> float:
    """Fator linear que leva a musica ao alvo, sem estourar."""
    lufs, peak = m.get("lufs"), m.get("peak") or 0.0
    if lufs is None or not np.isfinite(lufs):
        return 1.0
    db = float(np.clip(target - lufs, -MAX_CUT_DB, MAX_BOOST_DB))
    g = 10 ** (db / 20)
    if peak > 0:
        g = min(g, PEAK_CEIL / peak)
    return float(g)


def cached(path: Path) -> dict | None:
    try:
        m = json.loads((Path(path) / CACHE).read_text(encoding="utf-8"))
        return m if m.get("version") == VERSION else None
    except (OSError, ValueError):
        return None


def for_package(path: Path, inst: np.ndarray, sr: int) -> dict:
    """Medida do pacote: do loudness.json, ou medida agora e guardada."""
    m = cached(path)
    if m is None:
        m = measure(inst, sr)
        try:
            (Path(path) / CACHE).write_text(json.dumps(m), encoding="utf-8")
        except OSError:
            pass        # pasta so de leitura: mede de novo na proxima
    return m
