"""Configuracoes de audio, indexadas por dispositivo.

Regra do plano (FRONTEND.md 5.5): nunca globais. Trocar de fone nao pode zerar
a calibracao de latencia do outro. Ficam em settings.json ao lado do cliente,
porque e o motor de audio quem le.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from .paths import CLIENT_DIR

SETTINGS_PATH = CLIENT_DIR / "settings.json"

DEVICE_DEFAULTS: dict[str, Any] = {
    "rms_gate": None,           # None = usa o padrao do yin.py
    "latency_offset_ms": 0.0,   # ajuste fino somado a latencia do driver
}


class SettingsStore:
    def __init__(self, path: Path = SETTINGS_PATH) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {"last": {}, "devices": {}}
        if path.exists():
            try:
                self._data.update(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass   # arquivo corrompido: comeca do zero, sem derrubar o app

    def device(self, key: str) -> dict[str, Any]:
        with self._lock:
            stored = self._data["devices"].get(key, {})
            return {**DEVICE_DEFAULTS, **stored}

    def set_device(self, key: str, **values: Any) -> None:
        with self._lock:
            self._data["devices"].setdefault(key, {}).update(values)
            self._save()

    def last(self, name: str, default: Any = None) -> Any:
        return self._data["last"].get(name, default)

    def set_last(self, **values: Any) -> None:
        with self._lock:
            self._data["last"].update(values)
            self._save()

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=1, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
