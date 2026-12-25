"""Enumeracao de dispositivos de audio, agrupados por API do Windows.

O PortAudio lista o mesmo microfone uma vez por API (MME, DirectSound, WASAPI,
WDM-KS). Mostrar tudo junto confunde, entao a tela escolhe a API primeiro e
depois o dispositivo dentro dela.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

import sounddevice as sd

# Ordem de preferencia. WASAPI tem a menor latencia em modo compartilhado e e
# a recomendada pelo plano; MME fica como reserva porque sempre funciona.
PREFERRED_APIS = ("Windows WASAPI", "MME", "Windows DirectSound", "Windows WDM-KS")

RELEASE_S = 2.0                             # quanto esperar um aparelho que sumiu soltar
_leaving: list[threading.Thread] = []       # os que ainda estao sendo fechados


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


def close(streams: list, gone: bool = False) -> None:
    """Fecha o audio. Aparelho que sumiu pode demorar a soltar: esse fecha por fora,
    para a tela nao travar junto."""
    def work() -> None:
        for s in streams:
            try:
                (s.abort if gone else s.stop)()     # sumiu: nao ha o que terminar de tocar
            finally:
                s.close()
    if not gone:
        return work()
    t = threading.Thread(target=work, daemon=True, name="solta-som")
    t.start()
    _leaving.append(t)


def rescan() -> None:
    """Le de novo os aparelhos do Windows. O PortAudio monta a lista uma vez, ao
    iniciar: microfone plugado com o app aberto nao aparecia, e a saida era
    fechar e abrir. So pode ser chamado sem nenhum audio aberto. sounddevice
    nao tem funcao publica para isto; estas duas existem desde a versao 0.3."""
    for t in _leaving:
        t.join(RELEASE_S)
    _leaving[:] = [t for t in _leaving if t.is_alive()]
    if _leaving:                # reiniciar por cima de um aparelho ainda fechando pode derrubar o app
        raise RuntimeError("o Windows ainda está soltando o aparelho que saiu. Espere uns segundos")
    sd._terminate()
    sd._initialize()


def untouched(index: int | None):
    """Pede ao Windows o microfone sem tratamento. Cancelar eco e ruido, que o notebook faz
    sozinho, apagaria a musica e mexeria na voz, e sem a musica inteira nao da para
    desconta-la (engine/unmix.py). So existe no WASAPI; None: sem esse pedido. Com a
    conversao de taxa do Windows junto: sem ela, parte dos aparelhos recusa."""
    try:
        d = sd.query_devices(index, "input")
        if sd.query_hostapis(d["hostapi"])["name"] != "Windows WASAPI":
            return None
        s = sd.WasapiSettings(auto_convert=True)
        s._streaminfo.streamOption = sd._lib.eStreamOptionRaw
        return s
    except Exception:
        return None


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
