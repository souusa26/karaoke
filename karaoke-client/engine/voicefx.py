"""Retorno do microfone no fone, com eco de estudio e afinador automatico.

Roda dentro do callback de audio (engine/player.py), bloco a bloco (10 ms).
Tudo e numpy vetorizado por bloco, sem laco por amostra: o callback tem
10 ms e isto gasta bem menos de 1 ms.

So o SOM DO FONE passa por aqui. A nota continua sendo calculada sobre o
microfone cru: eco e afinador mudam o que a pessoa ouve, nunca a pontuacao.

Eco de estudio: seis filtros pente em paralelo (atrasos entre 30 e 45 ms,
primos entre si, com abafamento dos agudos), mais um eco curto de 110 ms.
Os atrasos sao maiores que o bloco, por isso o calculo fecha por bloco.

Afinador (auto tune cromatico): leva a voz para o semitom mais proximo.
A altura vem do detector da sessao (VoiceFX.midi, ~1 bloco de atraso);
o deslocamento e feito por linha de atraso com duas leituras cruzadas
(o pitch shifter classico de pedal), que soma ~10 ms ao retorno.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass
class VoiceParams:
    """Ajustes vivos: a interface muda, o callback le no bloco seguinte."""
    monitor: bool = True
    volume: float = 0.8        # 0..2, ganho do retorno (2 = 200%)
    echo: float = 0.25         # 0..1, quanto de eco de estudio
    tune: float = 0.0          # 0..1, forca do afinador (0 = desligado)
    boost: bool = True         # reforco automatico: leva a voz ao nivel da musica

    @classmethod
    def from_dict(cls, d: dict | None) -> "VoiceParams":
        d = d or {}
        return cls(monitor=bool(d.get("monitor", True)),
                   volume=float(d.get("volume", 0.8)),
                   echo=float(d.get("echo", 0.25)),
                   tune=float(d.get("tune", 0.0)),
                   boost=bool(d.get("boost", True)))

    def update(self, d: dict) -> None:
        for k in ("monitor", "volume", "echo", "tune", "boost"):
            if k in d:
                setattr(self, k, type(getattr(self, k))(d[k]))


class Reverb:
    COMBS_MS = (29.7, 33.1, 35.9, 38.3, 41.1, 43.7)
    SLAP_MS = 110.0

    def __init__(self, sr: int, block: int) -> None:
        self.delays = [max(block + 1, int(sr * ms / 1000)) for ms in self.COMBS_MS]
        self.slap = max(block + 1, int(sr * self.SLAP_MS / 1000))
        size = 1 << int(math.ceil(math.log2(max(self.delays + [self.slap]) + 2 * block + 2)))
        self.size = size
        self.bufs = [np.zeros(size, np.float32) for _ in self.delays]
        self.sbuf = np.zeros(size, np.float32)
        self.w = 0
        self.feedback = 0.78

    def process(self, x: np.ndarray) -> np.ndarray:
        n = len(x)
        idx = (self.w + np.arange(n)) % self.size
        wet = np.zeros(n, np.float32)
        for d, buf in zip(self.delays, self.bufs):
            past = buf[(idx - d) % self.size]
            past1 = buf[(idx - d - 1) % self.size]
            y = x + self.feedback * 0.5 * (past + past1)    # abafa os agudos
            buf[idx] = y
            wet += past
        wet *= 1.0 / len(self.delays)
        s = self.sbuf[(idx - self.slap) % self.size]
        self.sbuf[idx] = x + 0.3 * s
        self.w = (self.w + n) % self.size
        return wet + 0.35 * s


class PitchShifter:
    WINDOW_MS = 20.0

    def __init__(self, sr: int, block: int) -> None:
        self.win = int(sr * self.WINDOW_MS / 1000)
        self.size = 1 << int(math.ceil(math.log2(self.win * 2 + block * 4)))
        self.buf = np.zeros(self.size, np.float32)
        self.w = 0
        self.d = 0.0             # atraso da leitura 1, em [0, win)
        self.ratio = 1.0

    def process(self, x: np.ndarray, ratio: float) -> np.ndarray:
        n = len(x)
        idx = (self.w + np.arange(n)) % self.size
        self.buf[idx] = x
        # razao suave entre blocos: o afinador "desliza" para a nota
        r = np.linspace(self.ratio, ratio, n, endpoint=False)
        self.ratio = ratio
        d1 = (self.d + np.cumsum(1.0 - r)) % self.win
        self.d = float(d1[-1])
        d2 = (d1 + self.win / 2) % self.win
        out = np.zeros(n, np.float32)
        for d in (d1, d2):
            pos = (self.w + np.arange(n)) - d - 1.0
            i0 = np.floor(pos).astype(np.int64)
            frac = (pos - i0).astype(np.float32)
            a = self.buf[i0 % self.size]
            b = self.buf[(i0 + 1) % self.size]
            g = np.sin(np.pi * d / self.win).astype(np.float32) ** 2
            out += g * (a + frac * (b - a))
        self.w = (self.w + n) % self.size
        return out


class AutoLevel:
    """Reforco automatico do retorno. Microfone USB comum chega 30 a 40 dB
    abaixo da musica (medido em 11/12/2026: voz entre -44 e -37 dB RMS, musica
    perto de 0 dB). Leva a voz para TARGET_DB, com ganho maximo MAX_DB, e um
    portao de ruido: bloco abaixo de GATE_DB (silencio, chiado) nao sobe o
    ganho e e abafado, para o reforco nao virar chiado na caixa."""
    TARGET_DB = -18.0
    MAX_DB = 30.0
    GATE_DB = -56.0

    def __init__(self) -> None:
        self.gain = 1.0
        self.open = 0.0
        self._prev = 0.0          # ganho total do fim do bloco anterior

    def process(self, x: np.ndarray) -> np.ndarray:
        rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
        db = 20.0 * math.log10(max(rms, 1e-9))
        if db > self.GATE_DB:
            want = 10.0 ** (min(self.MAX_DB, max(0.0, self.TARGET_DB - db)) / 20.0)
            # sobe devagar (~300 ms), desce rapido (~50 ms): sem estouro no grito
            k = 0.03 if want > self.gain else 0.2
            self.gain += (want - self.gain) * k
            self.open = min(1.0, self.open + 0.5)
        else:
            self.open = max(0.0, self.open - 0.08)
        total = self.gain * self.open
        g = np.linspace(self._prev, total, len(x), dtype=np.float32)   # rampa: sem estalo
        self._prev = total
        return x * g


class VoiceFX:
    def __init__(self, params: VoiceParams, sr: int, block: int) -> None:
        self.p = params
        self.midi = math.nan      # ultima altura cantada (escrita pela sessao)
        self.reverb = Reverb(sr, block)
        self.level = AutoLevel()
        self.shifter = PitchShifter(sr, block)

    def ratio(self) -> float:
        m, tune = self.midi, self.p.tune
        if tune <= 0 or not math.isfinite(m):
            return 1.0
        semis = (round(m) - m) * min(1.0, tune)
        return float(2.0 ** (semis / 12.0))

    def process(self, mic: np.ndarray) -> np.ndarray:
        """mic: bloco mono float32. Devolve o retorno mono (ja com volume)."""
        x = mic.astype(np.float32, copy=False)
        if self.p.boost:
            x = self.level.process(x)
        if self.p.tune > 0:
            x = self.shifter.process(x, self.ratio())
        wet = self.reverb.process(x)          # roda sempre: a cauda nao corta
        e = min(1.0, max(0.0, self.p.echo))
        y = x * (1.0 - 0.3 * e) + wet * (1.4 * e)
        return np.clip(y * self.p.volume, -1.0, 1.0)

    def latency_ms(self, base_ms: float) -> float:
        return base_ms + (self.shifter.WINDOW_MS / 2 if self.p.tune > 0 else 0.0)
