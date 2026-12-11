"""Playback e CLOCK MESTRE.

Um unico stream duplex: o mesmo callback escreve o instrumental e le o
microfone. Assim a amostra k do microfone e a amostra k do playback nascem no
mesmo instante do driver, e o tempo da musica e um so: a posicao de leitura do
instrumental (AGENTE.md, invariante do clock unico).

Pausado, o callback manda silencio, nao avanca a posicao e descarta o
microfone. Com isso a linha do tempo do microfone e sempre a da musica.

O callback so copia: nada de analise, log ou sinal Qt.
"""

from __future__ import annotations

import queue
import threading
import time

import numpy as np
import sounddevice as sd

from .voicefx import VoiceFX, VoiceParams


class Player:
    def __init__(self, mix: np.ndarray, samplerate: int, in_device: int | None,
                 out_device: int | None, hop: int, in_device2: int | None = None,
                 voice: VoiceParams | None = None) -> None:
        self.mix = mix
        # Retorno do microfone no fone (engine/voicefx.py). So o fone ouve o
        # efeito; a fila da nota recebe o microfone cru.
        self.voice = voice or VoiceParams(monitor=False)
        self.fx = VoiceFX(self.voice, samplerate, hop)
        self.fx2 = VoiceFX(self.voice, samplerate, hop)
        self._mic2: list[np.ndarray] = []     # blocos do mic 2 para o retorno
        self.samplerate = samplerate
        self.hop = hop
        self.queue: queue.Queue[np.ndarray] = queue.Queue()
        self.overflows = 0

        self._pos = 0                       # amostras ja entregues ao driver
        self._stamp = time.perf_counter()   # quando _pos foi atualizado
        self._paused = True
        self.finished = threading.Event()

        self._stream = sd.Stream(
            samplerate=samplerate, blocksize=hop, dtype="float32",
            channels=(1, mix.shape[1]), device=(in_device, out_device),
            callback=self._callback,
        )
        lat_in, lat_out = self._stream.latency
        self.latency_in_s = float(lat_in)
        self.latency_out_s = float(lat_out)

        # Modo dupla: o segundo microfone e outro dispositivo, com relogio
        # proprio. Ele so entrega blocos enquanto a musica toca, entao a
        # contagem de amostras dele acompanha a da musica (deriva de relogio
        # entre placas USB: ~0,01 s em 3 min, abaixo de um quadro).
        self.queue2: queue.Queue[np.ndarray] | None = None
        self._stream2 = None
        self.latency_in2_s = 0.0
        if in_device2 is not None:
            self.queue2 = queue.Queue()
            self._stream2 = sd.InputStream(samplerate=samplerate, blocksize=hop, dtype="float32",
                                           channels=1, device=in_device2, callback=self._callback2)
            self.latency_in2_s = float(self._stream2.latency)

    # ---- thread de tempo real ---------------------------------------------

    def _callback(self, indata, outdata, frames, time_info, status) -> None:
        if status.input_overflow:
            self.overflows += 1
        if self._paused:
            outdata.fill(0)
            self._mic2.clear()
            return
        pos = self._pos
        end = pos + frames
        chunk = self.mix[pos:end]
        n = len(chunk)
        outdata[:n] = chunk
        if n < frames:
            outdata[n:] = 0
            self.finished.set()
        self._pos = end
        self._stamp = time.perf_counter()
        mic = indata[:, 0].copy()
        self.queue.put_nowait(mic)
        if self.voice.monitor and self.voice.volume > 0:
            try:
                back = self.fx.process(mic)
                if self._mic2:
                    m2 = self._mic2.pop(0)
                    if len(m2) == frames:
                        back = back + self.fx2.process(m2)
                outdata += back[:, None]
                np.clip(outdata, -1.0, 1.0, out=outdata)
            except Exception:       # efeito nunca derruba a musica
                pass

    def _callback2(self, indata, frames, time_info, status) -> None:
        if not self._paused:
            m = indata[:, 0].copy()
            self.queue2.put_nowait(m)
            if len(self._mic2) < 4:          # retorno: no maximo 40 ms na fila
                self._mic2.append(m)

    # ---- controle ---------------------------------------------------------

    def start(self) -> None:
        self._stream.start()
        if self._stream2 is not None:
            self._stream2.start()

    def play(self) -> None:
        self._stamp = time.perf_counter()
        self._paused = False

    def pause(self) -> None:
        self._paused = True

    @property
    def paused(self) -> bool:
        return self._paused

    def close(self) -> None:
        self._paused = True
        try:
            self._stream.stop()
        finally:
            self._stream.close()
        if self._stream2 is not None:
            try:
                self._stream2.stop()
            finally:
                self._stream2.close()

    # ---- clock ------------------------------------------------------------

    def heard_time(self) -> float:
        """Instante da musica que esta saindo no fone agora.

        Posicao entregue ao driver, menos a latencia de saida, interpolada
        entre callbacks para o movimento nao andar em degraus de 10 ms.
        """
        pos, stamp = self._pos, self._stamp
        t = pos / self.samplerate
        if not self._paused:
            t += min(time.perf_counter() - stamp, self.hop / self.samplerate)
        return max(0.0, t - self.latency_out_s)

    @property
    def duration(self) -> float:
        return len(self.mix) / self.samplerate


class DemoPlayer:
    """Player sem placa de som, para testes e para o modo --demo.

    Avanca no ritmo do relogio e entrega como "microfone" o proprio guia
    vocal da musica, ou seja, uma pessoa que canta exatamente como o original.
    Serve para conferir que pista, clock e nota final batem entre si.
    """

    def __init__(self, mix: np.ndarray, voice: np.ndarray | None, samplerate: int,
                 hop: int, speed: float = 1.0, duet: bool = False) -> None:
        self.mix = mix
        self.samplerate = samplerate
        self.hop = hop
        self.speed = speed
        self.queue: queue.Queue[np.ndarray] = queue.Queue()
        self.overflows = 0
        self.latency_in_s = 0.0
        self.latency_out_s = 0.0
        self.finished = threading.Event()
        mono = voice.mean(axis=1) if voice is not None else np.zeros(len(mix), np.float32)
        self._voice = mono.astype(np.float32)
        # Dupla de demonstracao: a voz original se reveza entre os dois
        # microfones a cada 10 s, e cada microfone tambem ouve o colega a
        # -20 dB (como dois headsets na mesma sala).
        self.queue2: queue.Queue[np.ndarray] | None = None
        self.latency_in2_s = 0.0
        if duet:
            self.queue2 = queue.Queue()
            turn = ((np.arange(len(mono)) // (10 * samplerate)) % 2).astype(np.float32)
            leak = 0.1
            self._voice2 = (mono * (turn + leak * (1 - turn))).astype(np.float32)
            self._voice = (mono * ((1 - turn) + leak * turn)).astype(np.float32)
        self._pos = 0
        self._stamp = time.perf_counter()
        self._paused = True
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        step = self.hop / self.samplerate / self.speed
        nxt = time.perf_counter()
        while not self._stop.is_set():
            if self._paused:
                time.sleep(0.005)
                nxt = time.perf_counter()
                continue
            pos = self._pos
            block = self._voice[pos:pos + self.hop]
            if len(block) < self.hop:
                self.finished.set()
                self._paused = True
                continue
            self.queue.put(block.copy())
            if self.queue2 is not None:
                self.queue2.put(self._voice2[pos:pos + self.hop].copy())
            self._pos = pos + self.hop
            self._stamp = time.perf_counter()
            nxt += step
            d = nxt - time.perf_counter()
            if d > 0:
                time.sleep(d)

    def start(self) -> None:
        self._thread.start()

    def play(self) -> None:
        self._stamp = time.perf_counter()
        self._paused = False

    def pause(self) -> None:
        self._paused = True

    @property
    def paused(self) -> bool:
        return self._paused

    def close(self) -> None:
        self._stop.set()

    def heard_time(self) -> float:
        t = self._pos / self.samplerate
        if not self._paused:
            t += min((time.perf_counter() - self._stamp) * self.speed, self.hop / self.samplerate)
        return t

    @property
    def duration(self) -> float:
        return len(self.mix) / self.samplerate
