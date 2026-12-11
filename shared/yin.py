"""
yin.py - Deteccao de altura em tempo real.

Implementacao do YIN (de Cheveigne & Kawahara, 2002) em numpy, com a funcao
de diferenca calculada por FFT.

Por que nao CREPE aqui: o cliente nao deve carregar torch. A referencia da
musica e extraida uma vez no servidor, com GPU e com calma, e ai CREPE vale a
pena. Em tempo real, sobre voz monofonica e limpa, o YIN entrega precisao de
poucos cents com custo despresivel.

A grade e a mesma da referencia: hop de 441 amostras a 44100 Hz, ou seja
10 ms por quadro. Casar as grades evita reamostrar contorno na hora de pontuar.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import fftconvolve

SR = 44100
WINDOW = 2048
HOP = 441                 # 10 ms
F_MIN = 65.0              # C2
F_MAX = 1100.0            # ~C#6
THRESHOLD = 0.15          # limiar absoluto do YIN
RMS_GATE = 0.005          # abaixo disso, considera silencio


def _difference(frame: np.ndarray, tau_max: int) -> np.ndarray:
    """
    d(tau) = soma_j (x[j] - x[j+tau])^2 para j em [0, W)

    Expandindo o quadrado, os dois termos de energia saem de somas cumulativas
    e o termo cruzado sai de uma correlacao via FFT. Fica O(n log n) em vez do
    O(n^2) da formula direta.
    """
    w = frame.size - tau_max
    x = frame.astype(np.float64)

    cs = np.concatenate(([0.0], np.cumsum(x * x)))
    taus = np.arange(tau_max)
    term1 = cs[w]                                   # energia da janela base
    term2 = cs[taus + w] - cs[taus]                 # energia da janela deslocada

    conv = fftconvolve(x, x[:w][::-1])
    cross = conv[w - 1: w - 1 + tau_max]

    return term1 + term2 - 2.0 * cross


def _cumulative_mean_normalized(d: np.ndarray) -> np.ndarray:
    """
    d'(tau) = d(tau) / ((1/tau) * soma_{k=1..tau} d(k))

    E o passo que elimina a preferencia trivial do YIN por tau = 0 e o que
    reduz erro de oitava em relacao a autocorrelacao pura.
    """
    out = np.ones_like(d)
    running = np.cumsum(d[1:])
    taus = np.arange(1, d.size)
    with np.errstate(divide="ignore", invalid="ignore"):
        out[1:] = d[1:] * taus / running
    out[~np.isfinite(out)] = 1.0
    return out


def _parabolic(d: np.ndarray, tau: int) -> float:
    """Interpola o minimo entre amostras. Sem isso a resolucao em notas agudas
    fica grosseira: a 800 Hz, um bin de tau inteiro ja vale mais de 20 cents."""
    if tau <= 0 or tau >= d.size - 1:
        return float(tau)
    a, b, c = d[tau - 1], d[tau], d[tau + 1]
    denom = 2.0 * (2.0 * b - a - c)
    if abs(denom) < 1e-12:
        return float(tau)
    return float(tau) + (a - c) / denom


def detect(
    frame: np.ndarray,
    sr: int = SR,
    f_min: float = F_MIN,
    f_max: float = F_MAX,
    threshold: float = THRESHOLD,
    rms_gate: float = RMS_GATE,
) -> tuple[float, float, float]:
    """
    Analisa um quadro.

    Retorna (f0_hz, confianca, rms). f0 vem 0.0 quando nao ha altura definida,
    e a confianca e 1 - d'(tau), ou seja quanto mais periodico o sinal, maior.
    """
    rms = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)))
    if rms < rms_gate:
        return 0.0, 0.0, rms

    tau_min = max(2, int(sr / f_max))
    tau_max = min(int(sr / f_min) + 1, frame.size // 2)
    if tau_max <= tau_min:
        return 0.0, 0.0, rms

    d = _difference(frame, tau_max)
    dp = _cumulative_mean_normalized(d)

    # Primeiro minimo local abaixo do limiar. "Primeiro" e nao "menor" de
    # proposito: o menor costuma cair em um multiplo de tau e produzir erro
    # de oitava para baixo.
    tau = -1
    t = tau_min
    while t < tau_max:
        if dp[t] < threshold:
            while t + 1 < tau_max and dp[t + 1] < dp[t]:
                t += 1
            tau = t
            break
        t += 1

    if tau < 0:
        tau = int(np.argmin(dp[tau_min:tau_max])) + tau_min
        if dp[tau] > 0.6:
            return 0.0, float(max(0.0, 1.0 - dp[tau])), rms

    refined = _parabolic(dp, tau)
    if refined <= 0:
        return 0.0, 0.0, rms

    f0 = sr / refined
    if not (f_min <= f0 <= f_max):
        return 0.0, 0.0, rms

    f0 = _spectral_refine(frame, f0, sr)
    return float(f0), float(max(0.0, 1.0 - dp[tau])), rms


_PAD = 4           # zero-padding do espectro, afina a interpolacao
_MAX_HARM = 4
_REFINE_LIMIT = 30.0   # cents


def _spectral_refine(frame: np.ndarray, f0: float, sr: int) -> float:
    """
    Refina o f0 do YIN usando o espectro.

    Motivo: a resolucao do YIN e limitada pelo passo inteiro de tau. A 988 Hz
    o periodo tem 44.6 amostras, entao um tau de diferenca ja vale 38 cents, e
    a interpolacao parabolica nao recupera isso (medido: 27 cents de erro).

    O truque e refinar sobre um harmonico alto. A resolucao do espectro e fixa
    em Hz, entao medir o 4o harmonico e depois dividir por 4 da precisao quatro
    vezes melhor em cents.

    Trava de seguranca: so aceita a correcao se ela ficar dentro de
    _REFINE_LIMIT do valor original. Assim o refinamento nunca pode introduzir
    erro de oitava, que e exatamente o que o YIN ja resolveu.
    """
    n = frame.size * _PAD
    spec = np.abs(np.fft.rfft(frame * np.hanning(frame.size), n=n))
    df = sr / n
    if spec.size < 4:
        return f0

    best_f, best_mag = f0, 0.0
    for k in range(1, _MAX_HARM + 1):
        target = f0 * k
        if target >= sr / 2 - 2 * df:
            break
        b = int(round(target / df))
        lo, hi = max(1, b - 2), min(spec.size - 1, b + 3)
        if hi <= lo:
            continue
        p = lo + int(np.argmax(spec[lo:hi]))
        if p <= 0 or p >= spec.size - 1:
            continue
        a0, a1, a2 = spec[p - 1], spec[p], spec[p + 1]
        denom = a0 - 2 * a1 + a2
        delta = 0.5 * (a0 - a2) / denom if abs(denom) > 1e-12 else 0.0
        if abs(delta) > 1.0:
            delta = 0.0
        cand = (p + delta) * df / k
        if a1 > best_mag and cand > 0:
            best_mag, best_f = a1, cand

    if abs(1200.0 * np.log2(best_f / f0)) <= _REFINE_LIMIT:
        return best_f
    return f0


def track(audio: np.ndarray, sr: int = SR, hop_s: float = 0.01,
          conf_min: float = 0.5, rms_gate: float = 1e-4) -> np.ndarray:
    """
    Contorno de altura de um audio inteiro, offline, na grade de hop_s.

    Uso: altura do instrumental, para reconhecer quando o microfone esta
    ouvindo a caixa de som (scoring.speaker_bleed_pitch). Gate baixo de
    proposito: aqui o sinal e o arquivo, nao um microfone com ruido.
    Devolve midi com NaN onde nao ha altura definida.
    """
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    hop = int(round(hop_s * sr))
    window = int(round(WINDOW * sr / SR))
    n = max(0, (len(audio) - window) // hop + 1)
    out = np.full(n, np.nan)
    for i in range(n):
        f0, conf, _ = detect(audio[i * hop: i * hop + window], sr, rms_gate=rms_gate)
        if f0 > 0 and conf >= conf_min:
            out[i] = 69.0 + 12.0 * np.log2(f0 / 440.0)
    return out


@dataclass
class StreamingPitch:
    """
    Buffer circular alimentado pelo callback de audio.

    O callback do sounddevice roda em thread de tempo real e nao pode fazer
    nada caro: ele so empurra amostras aqui. O consumo e a analise acontecem
    em outra thread, chamando poll().
    """
    sr: int = SR
    window: int = WINDOW
    hop: int = HOP
    rms_gate: float = RMS_GATE

    def __post_init__(self) -> None:
        self._buf = np.zeros(0, dtype=np.float32)
        self.frames: list[tuple[float, float, float]] = []
        self._n = 0

    def push(self, block: np.ndarray) -> None:
        if block.ndim > 1:
            block = block.mean(axis=1)
        self._buf = np.concatenate([self._buf, block.astype(np.float32)])

    def poll(self) -> list[tuple[float, float, float, float]]:
        """Consome o que der e devolve (tempo, f0, confianca, rms) por quadro."""
        out: list[tuple[float, float, float, float]] = []
        while self._buf.size >= self.window:
            f0, conf, rms = detect(
                self._buf[: self.window], self.sr, rms_gate=self.rms_gate
            )
            t = self._n * self.hop / self.sr
            out.append((t, f0, conf, rms))
            self.frames.append((f0, conf, rms))
            self._buf = self._buf[self.hop:]
            self._n += 1
        return out

    def to_arrays(self, conf_min: float = 0.5) -> tuple[np.ndarray, np.ndarray]:
        """Devolve (midi com NaN onde nao vozeado, rms), na grade do hop."""
        if not self.frames:
            return np.zeros(0), np.zeros(0)
        f0 = np.array([f for f, _, _ in self.frames])
        conf = np.array([c for _, c, _ in self.frames])
        rms = np.array([r for _, _, r in self.frames])
        midi = np.full(f0.shape, np.nan)
        ok = (f0 > 0) & (conf >= conf_min)
        midi[ok] = 69.0 + 12.0 * np.log2(f0[ok] / 440.0)
        return midi, rms
