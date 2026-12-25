"""Playback e CLOCK MESTRE.

Um unico stream duplex: o mesmo callback escreve o instrumental e le o
microfone. Assim a amostra k do microfone e a amostra k do playback nascem no
mesmo instante do driver, e o tempo da musica e um so: a posicao de leitura do
instrumental (AGENTE.md, invariante do clock unico).

Pausado, o callback manda silencio, nao avanca a posicao e descarta o
microfone. Com isso a linha do tempo do microfone e sempre a da musica.

O callback so copia e aplica o volume: nada de analise, log ou sinal Qt.
"""

from __future__ import annotations

import queue
import threading
import time

import numpy as np
import sounddevice as sd

from . import devices
from .voicefx import VoiceFX, VoiceParams

PEAK_BLOCK = 480        # trecho em que Mix guarda o pico (10 ms a 48 kHz)
SOUND_GONE_S = 1.5      # placa sem dar sinal por este tempo: cabo solto, TV desligada, bateria
MIC2_AHEAD = 30         # blocos que o microfone 2 pode andar na frente da musica


class Mix:
    """Instrumental e voz original, cada um com o seu volume, somados bloco a bloco.

    Ate 22/12/2026 a soma era feita uma vez, antes de tocar, e mexer no volume
    so valia na musica seguinte: quem achava a musica alta demais tinha de parar
    e recomecar. Sao duas multiplicacoes por bloco (medido: 3 us de 10.000), e o
    volume novo entra em rampa dentro do bloco, sem estalo."""

    def __init__(self, instrumental: np.ndarray, guide: np.ndarray | None = None,
                 gains: tuple[float, float] = (1.0, 0.0)) -> None:
        self.instrumental, self.guide = instrumental, guide
        self._peaks = [self._block_peaks(x) for x in (instrumental, guide)]
        self._target = self._now = self._safe(*gains)

    @staticmethod
    def _block_peaks(x: np.ndarray | None) -> np.ndarray:
        if x is None or not len(x):
            return np.zeros(1, np.float32)
        k = len(x) // PEAK_BLOCK
        parts = [x[:k * PEAK_BLOCK].reshape(k, -1), x[k * PEAK_BLOCK:].reshape(1, -1)]
        return np.concatenate([np.maximum(b.max(axis=1), -b.min(axis=1)) for b in parts if b.size])

    def _safe(self, instrumental: float, guide: float) -> tuple[float, float]:
        """Volumes ja reduzidos, se a soma passasse do maximo da placa. Usa o
        pico de cada trecho, para nao varrer a musica a cada toque no volume."""
        a, b = self._peaks
        n = max(len(a), len(b))
        total = np.pad(a, (0, n - len(a))) * instrumental + np.pad(b, (0, n - len(b))) * guide
        f = 1.0 / max(1.0, float(total.max()))
        return instrumental * f, guide * f

    def set_gains(self, instrumental: float, guide: float, ramp: bool = True) -> None:
        self._target = self._safe(instrumental, guide)     # troca unica: o callback le uma vez por bloco
        if not ramp:                                       # antes de tocar: ja comeca no volume certo
            self._now = self._target

    def read(self, pos: int, out: np.ndarray) -> int:
        """Preenche out com a musica a partir de pos (silencio depois do fim).
        Devolve quantas amostras havia. Roda no callback: nada de alocar muito."""
        a = self.instrumental[pos:pos + len(out)]
        n = len(a)
        out[n:] = 0
        if not n:
            return 0
        target, now = self._target, self._now
        gi, gg = target
        if target != now:
            r = np.linspace(0.0, 1.0, n, dtype=np.float32)[:, None]
            gi, gg = now[0] + (gi - now[0]) * r, now[1] + (gg - now[1]) * r
            self._now = target
        np.multiply(a, gi, out=out[:n])
        if self.guide is not None and (target[1] > 0 or now[1] > 0):
            out[:n] += self.guide[pos:pos + n] * gg
        return n

    def __len__(self) -> int:
        return len(self.instrumental)

    @property
    def channels(self) -> int:
        return self.instrumental.shape[1]

    @classmethod
    def of(cls, x: "Mix | np.ndarray") -> "Mix":
        return x if isinstance(x, cls) else cls(x)


class Player:
    def __init__(self, mix: Mix | np.ndarray, samplerate: int, in_device: int | None,
                 out_device: int | None, hop: int, in_device2: int | None = None,
                 voice: VoiceParams | None = None, room: bool = False, tap: bool = False) -> None:
        """room: o microfone ouve a caixa de som, entao o retorno fica mudo (daria
        microfonia). tap: cada bloco da fila leva o microfone e, ao lado, o que tocou
        naquele instante, para descontar a musica depois (engine/unmix.py)."""
        self.mix = Mix.of(mix)
        self.room, self.tap = room, tap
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
        # Um bloco de cada microfone para cada bloco de musica: quantos entraram na
        # fila, quantos a mais ou a menos eram para entrar, e quantos ainda pular
        self._sent, self._off, self._skip = [0, 0], [0, 0], [0, 0]
        self._alive = self._alive2 = time.perf_counter()     # ultimo sinal de cada placa

        self._stream = self._open(samplerate, hop, in_device, out_device)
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
            try:
                self._stream2 = sd.InputStream(samplerate=samplerate, blocksize=hop, dtype="float32",
                                               channels=1, device=in_device2, callback=self._callback2)
            except Exception:
                self._stream.close()         # nao deixa o primeiro preso aberto
                raise
            self.latency_in2_s = float(self._stream2.latency)

    def _open(self, samplerate: int, hop: int, in_device: int | None, out_device: int | None) -> sd.Stream:
        about = dict(samplerate=samplerate, blocksize=hop, dtype="float32",
                     channels=(1, self.mix.channels), device=(in_device, out_device), callback=self._callback)
        clean = devices.untouched(in_device) if self.tap else None
        if clean is not None:
            try:
                return sd.Stream(extra_settings=(clean, None), **about)
            except Exception:       # este aparelho nao entrega sem tratamento: vai do jeito comum
                pass
        return sd.Stream(**about)

    # ---- thread de tempo real ---------------------------------------------

    def _hear(self, k: int, q: queue.Queue, block: np.ndarray) -> None:
        if self._skip[k]:
            self._skip[k] -= 1
        else:
            q.put_nowait(block)
            self._sent[k] += 1

    def _callback(self, indata, outdata, frames, time_info, status) -> None:
        self._alive = time.perf_counter()
        if status.input_overflow:
            self.overflows += 1
        if self._paused:
            outdata.fill(0)
            self._mic2.clear()
            return
        pos = self._pos
        end = pos + frames
        if self.mix.read(pos, outdata) < frames:
            self.finished.set()
        self._pos = end
        self._stamp = time.perf_counter()
        mic = indata[:, 0].copy()
        if self.tap:
            both = np.empty((frames, 1 + outdata.shape[1]), np.float32)
            both[:, 0], both[:, 1:] = mic, outdata
            self._hear(0, self.queue, both)
        else:
            self._hear(0, self.queue, mic)
        if self.voice.monitor and self.voice.volume > 0 and not self.room:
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
        self._alive2 = time.perf_counter()
        # se a placa principal some, este microfone nao segue gravando sem a musica
        if not self._paused and (self._skip[1] or self._sent[1] - self._due(1) < MIC2_AHEAD):
            m = indata[:, 0].copy()
            self._hear(1, self.queue2, m)
            if len(self._mic2) < 4:          # retorno: no maximo 40 ms na fila
                self._mic2.append(m)

    # ---- controle ---------------------------------------------------------

    def start(self) -> None:
        self._alive = self._alive2 = time.perf_counter()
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

    def silent_for(self) -> float:
        """Segundos sem sinal da placa que toca a musica. Ela chama a cada 10 ms ate
        com a musica pausada; quando o aparelho some, para sem dar erro nenhum."""
        return time.perf_counter() - self._alive

    def silent2_for(self) -> float:
        """O mesmo para o segundo microfone da dupla."""
        return 0.0 if self.queue2 is None else time.perf_counter() - self._alive2

    @property
    def gone(self) -> bool:
        """Uma das placas sumiu, ou ja nao esta aberta: so volta abrindo de novo."""
        return (self._stream is None or (self._stream2 is None and self.queue2 is not None)
                or max(self.silent_for(), self.silent2_for()) > SOUND_GONE_S)

    def _due(self, k: int) -> int:
        """Quantos blocos o microfone k ja devia ter mandado, pela posicao da musica."""
        return self._pos // self.hop + self._off[k]

    def take_over(self, old: "Player") -> None:
        """Continua a musica de um Player cuja placa sumiu: mesmo ponto e mesmas filas,
        para a nota seguir valendo. Antes de play(). O que o microfone 2 gravou alem
        da musica, e a diferenca de atraso quando a volta e por outro aparelho, viram
        blocos pulados ou em silencio: cada voz segue no tempo dela."""
        self._pos, self.overflows = old._pos, old.overflows
        self.queue, self.queue2 = old.queue, old.queue2
        self._sent = list(old._sent)
        out = self.latency_out_s - old.latency_out_s
        for k, (q, now, was) in enumerate(((self.queue, self.latency_in_s, old.latency_in_s),
                                           (self.queue2, self.latency_in2_s, old.latency_in2_s))):
            if q is None:
                continue
            self._off[k] = old._off[k] - round((out + now - was) * self.samplerate / self.hop)
            extra = self._sent[k] - self._due(k)
            self._skip[k] = max(0, extra)
            blank = np.zeros((self.hop, 1 + self.mix.channels) if self.tap and not k else self.hop, np.float32)
            for _ in range(-extra):
                self._hear(k, q, blank)

    def close(self) -> None:
        self._paused = True
        gone, streams = self.gone, [s for s in (self._stream, self._stream2) if s is not None]
        self._stream = self._stream2 = None          # fechar de novo nao faz nada
        if streams:
            devices.close(streams, gone)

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

    def __init__(self, mix: Mix | np.ndarray, voice: np.ndarray | None, samplerate: int,
                 hop: int, speed: float = 1.0, duet: bool = False) -> None:
        self.mix = Mix.of(mix)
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

    gone = False

    def silent_for(self) -> float:
        return 0.0

    silent2_for = silent_for

    def heard_time(self) -> float:
        t = self._pos / self.samplerate
        if not self._paused:
            t += min((time.perf_counter() - self._stamp) * self.speed, self.hop / self.samplerate)
        return t

    @property
    def duration(self) -> float:
        return len(self.mix) / self.samplerate
