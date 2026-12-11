"""Analise em tempo real: captura -> yin -> estado para a tela.

Roda numa thread propria, a 100 Hz (um quadro a cada 10 ms). A tela le o
estado por snapshot() a 60 Hz. A diferenca e intencional (FRONTEND.md 5.2):
emitir sinal Qt por quadro de audio desperdica.

Nenhum sinal Qt sai daqui. Esta thread nao conhece Qt.
"""

from __future__ import annotations

import math
import queue
import threading
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from . import paths  # noqa: F401  (coloca shared/ no sys.path)
from .smooth import PitchSmoother
import yin
from scoring import ScoringConfig

HISTORY_S = 3.0            # mini pista: ultimos 3 segundos
NOISE_S = 3.0              # afericao de ruido de fundo
SUSTAIN_S = 4.0            # janela do teste de nota sustentada
SUSTAIN_MIN_VOICED_S = 1.0
CONF_MIN = 0.5             # mesmo padrao do sing.py


def window_for(sr: int) -> int:
    """Mantem a janela do YIN em ~46 ms em qualquer taxa de amostragem."""
    return int(round(yin.WINDOW * sr / yin.SR))


@dataclass
class _Measure:
    kind: str                       # "noise" ou "sustain"
    duration: float
    start_t: float
    values: list = field(default_factory=list)


class Analyzer:
    def __init__(self, source, rms_gate: float | None = None) -> None:
        self.source = source
        self.sr = source.samplerate
        self.hop = source.hop
        self.hop_s = self.hop / self.sr
        self.detector = yin.StreamingPitch(
            sr=self.sr, window=window_for(self.sr), hop=self.hop,
            rms_gate=rms_gate if rms_gate is not None else yin.RMS_GATE,
        )
        self.cfg = ScoringConfig()

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="analise", daemon=True)

        n_hist = int(HISTORY_S / self.hop_s)
        self._hist: deque[float] = deque([math.nan] * n_hist, maxlen=n_hist)
        self._smooth = PitchSmoother()      # so o grafico (engine/smooth.py)
        self._t = 0.0
        self._rms = 0.0
        self._peak = 0.0            # maior pico desde o ultimo snapshot
        self._f0 = 0.0
        self._conf = 0.0
        self._midi = math.nan
        self._measure: _Measure | None = None
        self._result: dict | None = None

    # ---- controle -------------------------------------------------------

    @property
    def rms_gate(self) -> float:
        return self.detector.rms_gate

    @rms_gate.setter
    def rms_gate(self, value: float) -> None:
        self.detector.rms_gate = float(value)   # atribuicao atomica, lida no proximo poll

    def start(self) -> None:
        self._thread.start()
        self.source.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            self.source.stop()
        finally:
            self._thread.join(timeout=1.0)

    def begin_measure(self, kind: str) -> None:
        dur = NOISE_S if kind == "noise" else SUSTAIN_S
        with self._lock:
            self._measure = _Measure(kind, dur, self._t)
            self._result = None

    def cancel_measure(self) -> None:
        with self._lock:
            self._measure = None

    # ---- leitura pela tela ----------------------------------------------

    def snapshot(self) -> dict:
        """Chamado pela thread da UI a 60 Hz. Copia barata sob lock."""
        with self._lock:
            m = self._measure
            snap = {
                "t": self._t,
                "rms": self._rms,
                "peak": self._peak,
                "f0": self._f0,
                "conf": self._conf,
                "midi": self._midi,
                "history": list(self._hist),
                "measuring": m.kind if m else "",
                "measureLeft": max(0.0, m.duration - (self._t - m.start_t)) if m else 0.0,
                "result": self._result,
                "overflows": self.source.overflows,
            }
            self._peak = 0.0
            self._result = None
        return snap

    # ---- thread de analise ----------------------------------------------

    def _run(self) -> None:
        q = self.source.queue
        while not self._stop.is_set():
            try:
                block = q.get(timeout=0.1)
            except queue.Empty:
                continue
            peak = float(np.max(np.abs(block)))
            self.detector.push(block)
            while True:                      # drena o que acumulou
                try:
                    b = q.get_nowait()
                except queue.Empty:
                    break
                peak = max(peak, float(np.max(np.abs(b))))
                self.detector.push(b)
            frames = self.detector.poll()
            self.detector.frames.clear()     # o historico longo nao e usado aqui
            with self._lock:
                self._peak = max(self._peak, peak)
                for t, f0, conf, rms in frames:
                    self._frame(t, f0, conf, rms)

    def _frame(self, t: float, f0: float, conf: float, rms: float) -> None:
        midi = 69.0 + 12.0 * math.log2(f0 / 440.0) if f0 > 0 and conf >= CONF_MIN else math.nan
        shown = self._smooth.feed(midi)
        self._t, self._f0, self._conf, self._rms, self._midi = t, f0, conf, rms, shown
        self._hist.append(shown)

        m = self._measure
        if m is None:
            return
        if m.kind == "noise":
            m.values.append(rms)
        elif not math.isnan(midi):
            m.values.append(midi)
        if t - m.start_t >= m.duration:
            self._result = self._finish(m)
            self._measure = None

    def _finish(self, m: _Measure) -> dict:
        if m.kind == "noise":
            r = np.asarray(m.values) if m.values else np.zeros(1)
            floor = float(np.percentile(r, 95))
            # Gate sugerido: 3x o piso (~10 dB acima), nunca abaixo de 0.002
            # nem acima de 0.05 (voz normal passa de 0.05 com folga).
            gate = float(np.clip(floor * 3.0, 0.002, 0.05))
            return {"kind": "noise", "floor": floor, "suggestedGate": gate}

        voiced_s = len(m.values) * self.hop_s
        if voiced_s < SUSTAIN_MIN_VOICED_S:
            return {"kind": "sustain", "ok": False, "voicedS": voiced_s}
        sung = np.asarray(m.values)
        # Mesma conta do scoring.py: dispersao em cents e nota pela sigma.
        spread = float(np.std(sung)) * 100.0
        score = float(np.exp(-((spread / self.cfg.stability_sigma_cents) ** 2))) * 100.0
        return {
            "kind": "sustain", "ok": True, "voicedS": voiced_s,
            "midi": float(np.median(sung)), "spreadCents": spread, "score": score,
        }
