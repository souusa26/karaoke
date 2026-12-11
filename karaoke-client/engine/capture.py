"""Captura de microfone.

O callback roda na thread de tempo real do PortAudio. Ele copia o bloco para
uma fila e sai: sem analise, sem sinal Qt, sem log. Qualquer coisa mais cara
ali produz estouro de buffer e clique no audio (AGENTE.md, invariante 1).

Nada de cancelamento de eco, supressao de ruido ou ganho automatico: o AGC
mata a dimensao de dinamica e a supressao deforma o contorno de altura. O
PortAudio nao liga nenhum desses por conta propria; se o Windows tiver
"aprimoramentos de audio" ativos no dispositivo, desligue-os no painel de som.
"""

from __future__ import annotations

import queue
import threading
import time

import numpy as np
import sounddevice as sd


class MicCapture:
    """Microfone real."""

    def __init__(self, device: int | None, samplerate: int, hop: int) -> None:
        self.samplerate = samplerate
        self.hop = hop
        self.queue: queue.Queue[np.ndarray] = queue.Queue()
        self.overflows = 0
        self._stream = sd.InputStream(
            device=device,
            samplerate=samplerate,
            blocksize=hop,
            channels=1,
            dtype="float32",
            callback=self._callback,
        )

    def _callback(self, indata, frames, time_info, status) -> None:
        if status.input_overflow:
            self.overflows += 1          # so um inteiro, nada de print aqui
        self.queue.put_nowait(indata[:, 0].copy())

    @property
    def latency_s(self) -> float:
        return float(self._stream.latency)

    def start(self) -> None:
        self._stream.start()

    def stop(self) -> None:
        self._stream.stop()
        self._stream.close()


class SyntheticCapture:
    """Fonte sintetica em tempo real, para testar a tela sem microfone.

    Gera uma voz artificial (fundamental mais harmonicos, vibrato leve) que
    percorre uma melodia com pausas. Uso: python main.py --demo
    """

    MELODY = [(57, 0.6), (None, 0.2), (60, 0.5), (62, 0.5), (64, 0.9),
              (None, 0.3), (62, 0.4), (60.3, 0.6), (57, 1.0), (None, 0.6)]

    def __init__(self, samplerate: int = 44100, hop: int = 441) -> None:
        self.samplerate = samplerate
        self.hop = hop
        self.queue: queue.Queue[np.ndarray] = queue.Queue()
        self.overflows = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    @property
    def latency_s(self) -> float:
        return 0.0

    def _signal(self) -> np.ndarray:
        sr = self.samplerate
        parts = []
        for midi, dur in self.MELODY:
            n = int(dur * sr)
            if midi is None:
                parts.append(np.random.randn(n).astype(np.float32) * 0.0005)
                continue
            t = np.arange(n) / sr
            f = 440.0 * 2 ** ((midi - 69) / 12) * (1 + 0.004 * np.sin(2 * np.pi * 5.5 * t))
            ph = 2 * np.pi * np.cumsum(f) / sr
            x = sum(np.sin(k * ph) / k for k in range(1, 5))
            env = np.minimum(1, np.minimum(t / 0.03, (dur - t) / 0.05))
            parts.append((0.15 * x * env).astype(np.float32))
        return np.concatenate(parts)

    def _run(self) -> None:
        sig = self._signal()
        pos, t0, k = 0, time.perf_counter(), 0
        while not self._stop.is_set():
            block = np.take(sig, range(pos, pos + self.hop), mode="wrap")
            pos = (pos + self.hop) % sig.size
            self.queue.put(block)
            k += 1
            delay = t0 + k * self.hop / self.samplerate - time.perf_counter()
            if delay > 0:
                time.sleep(delay)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
