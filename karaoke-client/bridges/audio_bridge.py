"""Ponte entre o motor de audio e o QML.

Le o snapshot do Analyzer uma vez por quadro de video e emite UM sinal
(frameChanged). Nada de sinal por quadro de audio.

Quem chama tick() e o FrameAnimation em Main.qml, sincronizado com o vsync da
tela. Um QTimer fixo de 16 ms foi medido e descartado: num monitor de 144 Hz
ele alterna 2 e 3 vsyncs entre atualizacoes (14 e 21 ms) e o movimento
tropeca. Em tela de 60 Hz o resultado e o mesmo de antes.
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import Property, QObject, Signal, Slot

from engine import devices, plain
from engine.capture import MicCapture, SyntheticCapture
from engine.realtime import Analyzer
from engine.settings_store import SettingsStore
import yin  # disponivel via engine.paths

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
METER_FLOOR_DB = -60.0
METER_RELEASE_DB_S = 30.0      # queda do medidor, para nao tremer
CLIP_LEVEL = 0.99
CLIP_HOLD_S = 1.5


def note_name(midi: float) -> str:
    i = int(round(midi))
    return f"{NOTE_NAMES[i % 12]}{i // 12 - 1}"


class AudioBridge(QObject):
    frameChanged = Signal()       # tempo real, 60 Hz
    configChanged = Signal()      # dispositivos, latencia, gate, estado
    measureFinished = Signal(str) # "noise" ou "sustain"

    def __init__(self, store: SettingsStore, demo: bool = False) -> None:
        super().__init__()
        self._store = store
        self._demo = demo
        self._analyzer: Analyzer | None = None
        self._error = ""

        apis = devices.host_apis()
        self._apis = apis
        self._api = store.last("hostapi") if store.last("hostapi") in apis else (apis[0] if apis else "")
        self._inputs: list[devices.Device] = []
        self._outputs: list[devices.Device] = []
        self._in_i = -1
        self._out_i = -1
        self._reload_devices()

        self._in_latency_ms = 0.0
        self._samplerate = 0
        self._noise: dict = {}
        self._sustain: dict = {}

        # Estado de tempo real ja suavizado para a tela.
        self._snap: dict = {"history": []}
        self._level_db = METER_FLOOR_DB
        self._clip_until = 0.0
        self._last_tick = time.perf_counter()


    # ---- dispositivos ---------------------------------------------------

    def _reload_devices(self) -> None:
        self._inputs = devices.list_devices(self._api, "input") if self._api else []
        self._outputs = devices.list_devices(self._api, "output") if self._api else []
        self._in_i = self._pick(self._inputs, "input")
        self._out_i = self._pick(self._outputs, "output")

    def rescan(self) -> str:
        """Procura aparelhos plugados ou tirados depois que o app abriu. Quem
        chama garante que nenhuma musica esta aberta (app_bridge.refreshDevices).
        Devolve o que mudou, para o aviso na tela."""
        running = self._analyzer is not None
        self.stop()
        old = {d.name for d in self._inputs + self._outputs}
        devices.rescan()
        self._apis = devices.host_apis()
        if self._api not in self._apis:
            self._api = self._apis[0] if self._apis else ""
        self._reload_devices()
        new = {d.name for d in self._inputs + self._outputs}
        self._error = "" if self._inputs else "nenhum microfone encontrado"
        if running:
            self.start()
        self.configChanged.emit()
        came, left = sorted(new - old), sorted(old - new)
        return " · ".join(([f"Encontrado: {', '.join(came)}"] if came else [])
                          + ([f"Saiu: {', '.join(left)}"] if left else [])) or "Nenhum aparelho novo encontrado"

    def _pick(self, devs: list[devices.Device], kind: str) -> int:
        last = self._store.last(f"{kind}_key")
        for i, d in enumerate(devs):
            if d.key == last:
                return i
        default = devices.default_index(self._api, kind)
        for i, d in enumerate(devs):
            if d.index == default:
                return i
        return 0 if devs else -1

    def _in_dev(self) -> devices.Device | None:
        return self._inputs[self._in_i] if 0 <= self._in_i < len(self._inputs) else None

    def _out_dev(self) -> devices.Device | None:
        return self._outputs[self._out_i] if 0 <= self._out_i < len(self._outputs) else None

    def pair(self) -> tuple[str, str]:
        """Nomes do microfone e da saida em uso."""
        i, o = self._in_dev(), self._out_dev()
        return i.name if i else "", o.name if o else ""

    def _pair_key(self) -> str:
        i, o = self._in_dev(), self._out_dev()
        return f"{i.key if i else '-'} >> {o.key if o else '-'}"

    # ---- controle -------------------------------------------------------

    @Slot(str)
    def setHostApi(self, api: str) -> None:
        if api == self._api:
            return
        self._api = api
        self._store.set_last(hostapi=api)
        self._reload_devices()
        self._restart_if_running()

    @Slot(int)
    def setInput(self, i: int) -> None:
        if i == self._in_i:
            return
        self._in_i = i
        if self._in_dev():
            self._store.set_last(input_key=self._in_dev().key)
        self._noise = {}
        self._restart_if_running()

    @Slot(int)
    def setOutput(self, i: int) -> None:
        if i == self._out_i:
            return
        self._out_i = i
        if self._out_dev():
            self._store.set_last(output_key=self._out_dev().key)
        self.configChanged.emit()

    @Slot()
    def start(self) -> None:
        self.stop()
        self._error = ""
        try:
            if self._demo:
                source = SyntheticCapture()
            else:
                dev = self._in_dev()
                if dev is None:
                    raise RuntimeError("não achei nenhum microfone. Ligue um e toque em "
                                       "Procurar aparelhos de novo, em Configurações > Microfone")
                sr = int(dev.samplerate)
                source = MicCapture(dev.index, sr, hop=sr // 100)
            gate = self._device_cfg().get("rms_gate")
            self._analyzer = Analyzer(source, rms_gate=gate)
            self._analyzer.start()
            self._samplerate = source.samplerate
            self._in_latency_ms = source.latency_s * 1000.0
        except Exception as e:  # PortAudio devolve erros variados por driver
            self._analyzer = None
            self._error = plain.sound(e)
        self.configChanged.emit()

    @Slot()
    def stop(self) -> None:
        if self._analyzer:
            self._analyzer.stop()
            self._analyzer = None
        self._snap = {"history": []}
        self._level_db = METER_FLOOR_DB
        self.configChanged.emit()
        self.frameChanged.emit()

    def _restart_if_running(self) -> None:
        if self._analyzer:
            self.start()
        else:
            self.configChanged.emit()

    # ---- microfone 2 (modo dupla) ------------------------------------------

    def _in2_dev(self) -> devices.Device | None:
        key = self._store.last("input2_key")
        return next((d for d in self._inputs if d.key == key), None) if key else None

    @Property(int, notify=configChanged)
    def input2Index(self) -> int:
        """-1 = sem segundo microfone."""
        d = self._in2_dev()
        return self._inputs.index(d) if d else -1

    @Slot(int)
    def setInput2(self, i: int) -> None:
        d = self._inputs[i] if 0 <= i < len(self._inputs) else None
        self._store.set_last(input2_key=d.key if d else "")
        self.configChanged.emit()

    @Property(bool, notify=configChanged)
    def hasMic2(self) -> bool:
        return self._demo or self._in2_dev() is not None

    def _device_cfg(self) -> dict:
        d = self._in_dev()
        return self._store.device(d.key) if d else {}

    def perform_config(self) -> dict:
        """O que a tela de execucao precisa: os mesmos dispositivos, gate e
        ajuste de latencia escolhidos no teste de microfone."""
        i, o = self._in_dev(), self._out_dev()
        if not self._demo and (i is None or o is None):
            raise RuntimeError("não achei o microfone ou a saída de som. Confira os cabos e a escolha em "
                               "Configurações > Microfone")
        sr = int(i.samplerate) if i else 44100
        if o and int(o.samplerate) != sr and self._api == "Windows WASAPI":
            raise RuntimeError(f"este microfone ({sr} Hz) e esta saída de som ({int(o.samplerate)} Hz) não "
                               "funcionam juntos. Em Configurações > Microfone, troque um deles ou escolha "
                               "MME em API de áudio")
        return {
            "demo": self._demo,
            "in_index": i.index if i else None,
            "out_index": o.index if o else None,
            "samplerate": sr,
            "rms_gate": self._device_cfg().get("rms_gate"),
            "offset_ms": float(self._store.device(self._pair_key())["latency_offset_ms"]),
            "in2_index": self._in2_dev().index if self._in2_dev() else None,
            "rms_gate2": self._store.device(self._in2_dev().key).get("rms_gate") if self._in2_dev() else None,
        }

    @Slot()
    def measureNoise(self) -> None:
        if self._analyzer:
            self._noise = {}
            self._analyzer.begin_measure("noise")

    @Slot()
    def measureSustain(self) -> None:
        if self._analyzer:
            self._sustain = {}
            self._analyzer.begin_measure("sustain")

    @Slot()
    def cancelMeasure(self) -> None:
        if self._analyzer:
            self._analyzer.cancel_measure()

    @Slot()
    def applySuggestedGate(self) -> None:
        if self._noise.get("suggestedGate"):
            self.setGate(self._noise["suggestedGate"])

    @Slot(float)
    def setGate(self, value: float) -> None:
        if self._in_dev():
            self._store.set_device(self._in_dev().key, rms_gate=float(value))
        if self._analyzer:
            self._analyzer.rms_gate = value
        self.configChanged.emit()

    @Slot()
    def resetGate(self) -> None:
        self.setGate(yin.RMS_GATE)

    @Slot(float)
    def setLatencyOffset(self, ms: float) -> None:
        self._store.set_device(self._pair_key(), latency_offset_ms=round(float(ms), 1))
        self.configChanged.emit()

    # ---- tique por quadro de video -------------------------------------------------

    @Slot()
    def tick(self) -> None:
        """Um por quadro de video, chamado pelo FrameAnimation do QML."""
        if not self._analyzer:
            return
        now = time.perf_counter()
        dt, self._last_tick = now - self._last_tick, now
        s = self._analyzer.snapshot()

        db = 20 * math.log10(max(s["rms"], 1e-9))
        self._level_db = max(db, self._level_db - METER_RELEASE_DB_S * dt, METER_FLOOR_DB)
        if s["peak"] >= CLIP_LEVEL:
            self._clip_until = now + CLIP_HOLD_S
        self._snap = s

        r = s.get("result")
        if r:
            if r["kind"] == "noise":
                self._noise = r
            else:
                self._sustain = r
            self.configChanged.emit()
            self.measureFinished.emit(r["kind"])
        self.frameChanged.emit()

    # ---- propriedades de tempo real -------------------------------------

    def _midi(self) -> float:
        return self._snap.get("midi", math.nan)

    @Property(float, notify=frameChanged)
    def level(self) -> float:
        """0..1, escala em dB de -60 a 0."""
        return (self._level_db - METER_FLOOR_DB) / -METER_FLOOR_DB

    @Property(float, notify=frameChanged)
    def levelDb(self) -> float:
        return self._level_db

    @Property(float, notify=frameChanged)
    def gateLevel(self) -> float:
        """Posicao do gate na mesma escala do medidor."""
        db = 20 * math.log10(max(self.rmsGate, 1e-9))
        return max(0.0, (db - METER_FLOOR_DB) / -METER_FLOOR_DB)

    @Property(bool, notify=frameChanged)
    def clipping(self) -> bool:
        return time.perf_counter() < self._clip_until

    @Property(bool, notify=frameChanged)
    def voiced(self) -> bool:
        return not math.isnan(self._midi())

    @Property(float, notify=frameChanged)
    def f0(self) -> float:
        return self._snap.get("f0", 0.0) if self.voiced else 0.0

    @Property(float, notify=frameChanged)
    def midi(self) -> float:
        m = self._midi()
        return 0.0 if math.isnan(m) else m

    @Property(str, notify=frameChanged)
    def noteName(self) -> str:
        return note_name(self._midi()) if self.voiced else ""

    @Property(float, notify=frameChanged)
    def cents(self) -> float:
        m = self._midi()
        return 0.0 if math.isnan(m) else (m - round(m)) * 100.0

    @Property(float, notify=frameChanged)
    def confidence(self) -> float:
        return self._snap.get("conf", 0.0)

    @Property("QVariantList", notify=frameChanged)
    def history(self) -> list:
        """Ultimos 3 s de altura em MIDI, 0 onde nao houve voz."""
        return [0.0 if math.isnan(v) else v for v in self._snap.get("history", [])]

    @Property(str, notify=frameChanged)
    def measuring(self) -> str:
        return self._snap.get("measuring", "")

    @Property(float, notify=frameChanged)
    def measureLeft(self) -> float:
        return self._snap.get("measureLeft", 0.0)

    @Property(int, notify=frameChanged)
    def overflows(self) -> int:
        return self._snap.get("overflows", 0)

    # ---- propriedades de configuracao -----------------------------------

    @Property(bool, notify=configChanged)
    def demo(self) -> bool:
        return self._demo

    @Property(bool, notify=configChanged)
    def running(self) -> bool:
        return self._analyzer is not None

    @Property(str, notify=configChanged)
    def error(self) -> str:
        return self._error

    @Property("QVariantList", notify=configChanged)
    def hostApis(self) -> list:
        return self._apis

    @Property(str, notify=configChanged)
    def hostApi(self) -> str:
        return self._api

    @Property("QVariantList", notify=configChanged)
    def inputDevices(self) -> list:
        return [d.to_dict() for d in self._inputs]

    @Property("QVariantList", notify=configChanged)
    def outputDevices(self) -> list:
        return [d.to_dict() for d in self._outputs]

    @Property(int, notify=configChanged)
    def inputIndex(self) -> int:
        return self._in_i

    @Property(int, notify=configChanged)
    def outputIndex(self) -> int:
        return self._out_i

    @Property(str, notify=configChanged)
    def outputName(self) -> str:
        """Nome do fone escolhido, para a previa tocar no mesmo lugar."""
        o = self._out_dev()
        return o.name if o else ""

    @Property(int, notify=configChanged)
    def samplerate(self) -> int:
        return self._samplerate

    @Property(float, notify=configChanged)
    def inputLatencyMs(self) -> float:
        if self._analyzer:
            return self._in_latency_ms
        d = self._in_dev()
        return d.latency_ms if d else 0.0

    @Property(float, notify=configChanged)
    def outputLatencyMs(self) -> float:
        d = self._out_dev()
        return d.latency_ms if d else 0.0

    @Property(float, notify=configChanged)
    def latencyOffsetMs(self) -> float:
        return float(self._store.device(self._pair_key())["latency_offset_ms"])

    @Property(float, notify=configChanged)
    def totalLatencyMs(self) -> float:
        return self.inputLatencyMs + self.outputLatencyMs + self.latencyOffsetMs

    @Property(float, notify=configChanged)
    def rmsGate(self) -> float:
        if self._analyzer:
            return self._analyzer.rms_gate
        g = self._device_cfg().get("rms_gate")
        return g if g is not None else yin.RMS_GATE

    @Property(float, notify=configChanged)
    def defaultGate(self) -> float:
        return yin.RMS_GATE

    @Property("QVariantMap", notify=configChanged)
    def noiseResult(self) -> dict:
        return self._noise

    @Property("QVariantMap", notify=configChanged)
    def sustainResult(self) -> dict:
        r = dict(self._sustain)
        if r.get("ok"):
            r["noteName"] = note_name(r["midi"])
        return r
