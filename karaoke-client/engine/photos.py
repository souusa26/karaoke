"""Fotos dos convidados (opcionais), tiradas na pagina do celular.

A pagina ja reduz a foto para 320x320 em JPEG antes de enviar; aqui so se
confere que e JPEG e pequeno. Fica numa pasta desta maquina (data/photos),
uma por pessoa, com o nome do arquivo derivado do nome normalizado. Nao vai
para o servidor nem para a internet. A pessoa pode remover pela pagina, e
Configuracoes > Rede apaga todas.
"""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path

from .paths import CLIENT_DIR
from .library import server_db

ROOT = CLIENT_DIR / "data" / "photos"
MAX_BYTES = 400_000


class PhotoStore:
    def __init__(self, root: Path = ROOT) -> None:
        self.root = Path(root)
        self.rev = 0                      # muda a cada foto nova (QML recarrega)
        self.listeners: list = []
        self._lock = threading.Lock()

    def _file(self, name: str) -> Path:
        key = server_db.normalize_name(name or "")
        return self.root / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:16] + ".jpg")

    def path(self, name: str) -> Path | None:
        if not name:
            return None
        p = self._file(name)
        return p if p.exists() else None

    def save(self, name: str, data: bytes) -> None:
        if not name.strip():
            raise ValueError("diga seu nome antes da foto")
        if len(data) > MAX_BYTES:
            raise ValueError("foto grande demais")
        if not data.startswith(b"\xff\xd8"):
            raise ValueError("a foto precisa ser JPEG")
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            tmp = self._file(name).with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(self._file(name))
        self._changed()

    def delete(self, name: str) -> None:
        p = self.path(name)
        if p:
            p.unlink(missing_ok=True)
            self._changed()

    def clear(self) -> int:
        n = 0
        for p in self.root.glob("*.jpg") if self.root.exists() else []:
            p.unlink(missing_ok=True)
            n += 1
        self._changed()
        return n

    def count(self) -> int:
        return len(list(self.root.glob("*.jpg"))) if self.root.exists() else 0

    def _changed(self) -> None:
        self.rev += 1
        for f in list(self.listeners):
            f()
