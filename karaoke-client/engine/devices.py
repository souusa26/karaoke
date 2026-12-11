"""Enumeracao de dispositivos de audio, agrupados por API do Windows.

O PortAudio lista o mesmo microfone uma vez por API (MME, DirectSound, WASAPI,
WDM-KS). Mostrar tudo junto confunde, entao a tela escolhe a API primeiro e
depois o dispositivo dentro dela.
"""

from __future__ import annotations

from dataclasses import dataclass

import sounddevice as sd

# Ordem de preferencia. WASAPI tem a menor latencia em modo compartilhado e e
# a recomendada pelo plano; MME fica como reserva porque sempre funciona.
PREFERRED_APIS = ("Windows WASAPI", "MME", "Windows DirectSound", "Windows WDM-KS")


@dataclass
class Device:
    index: int
    name: str
    hostapi: str
    channels: int
    samplerate: float
    latency_ms: float          # latencia baixa reportada pelo driver

    @property
    def key(self) -> str:
        """Identificador estavel entre execucoes. O indice muda quando se
        pluga outro aparelho; API + nome nao."""
        return f"{self.hostapi}|{self.name}"

    def to_dict(self) -> dict:
        return {
            "index": self.index,
            "name": self.name,
            "hostapi": self.hostapi,
            "key": self.key,
            "samplerate": int(self.samplerate),
            "latencyMs": round(self.latency_ms, 1),
        }


def host_apis() -> list[str]:
    names = [a["name"] for a in sd.query_hostapis()]
    ordered = [n for n in PREFERRED_APIS if n in names]
    return ordered + [n for n in names if n not in ordered]


def list_devices(hostapi: str, kind: str) -> list[Device]:
    """kind: 'input' ou 'output'."""
    apis = sd.query_hostapis()
    out: list[Device] = []
    for i, d in enumerate(sd.query_devices()):
        api = apis[d["hostapi"]]["name"]
        if api != hostapi:
            continue
        ch = d["max_input_channels"] if kind == "input" else d["max_output_channels"]
        if ch <= 0:
            continue
        lat = d["default_low_input_latency"] if kind == "input" else d["default_low_output_latency"]
        out.append(Device(i, d["name"], api, ch, d["default_samplerate"], lat * 1000.0))
    return out


def default_index(hostapi: str, kind: str) -> int | None:
    """Dispositivo padrao daquela API, ou None."""
    for a in sd.query_hostapis():
        if a["name"] == hostapi:
            idx = a["default_input_device"] if kind == "input" else a["default_output_device"]
            return idx if idx is not None and idx >= 0 else None
    return None
