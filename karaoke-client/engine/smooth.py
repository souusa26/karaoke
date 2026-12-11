"""Suavizacao da linha da voz NA TELA (pedido do usuario em 11/12/2026: a
linha subia e descia demais).

So o desenho passa por aqui. A nota continua usando a altura crua de cada
quadro (a mediana por nota ja ignora os picos), entao suavizar a tela nao
muda a pontuacao.

Tres passos por quadro de 10 ms:
1. mediana dos ultimos 5 quadros: pico isolado e falha de um quadro somem;
   a linha so aparece com 3 dos 5 quadros com voz;
2. salto de oitava (o detector as vezes pega o dobro ou a metade): volta para
   a oitava da linha atual;
3. media movel exponencial: segue mudanca real de nota em ~50 ms e alisa o
   tremido menor que um semitom.
"""

from __future__ import annotations

import math
from collections import deque


class PitchSmoother:
    WINDOW = 5
    MIN_VOICED = 3
    FOLLOW = 0.35       # dentro de um semitom: alisa
    JUMP = 0.7          # troca de nota: segue rapido

    def __init__(self) -> None:
        self._win: deque[float] = deque(maxlen=self.WINDOW)
        self._s = math.nan

    def reset(self) -> None:
        self._win.clear()
        self._s = math.nan

    def feed(self, midi: float) -> float:
        self._win.append(midi)
        vals = sorted(v for v in self._win if not math.isnan(v))
        if len(vals) < self.MIN_VOICED:
            self._s = math.nan
            return math.nan
        m = vals[len(vals) // 2]
        s = self._s
        if math.isnan(s):
            self._s = m
            return m
        d = m - s
        if abs(abs(d) - 12.0) < 1.0:              # pulo de oitava do detector
            m -= math.copysign(12.0, d)
            d = m - s
        self._s = s + d * (self.FOLLOW if abs(d) < 1.0 else self.JUMP)
        return self._s
