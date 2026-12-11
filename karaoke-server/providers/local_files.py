"""
providers/local_files.py - Arquivos que ja estao no disco.

Cobre as tres portas de entrada local:

  1. Pasta vigiada no Windows, para importar acervo em lote
  2. Upload pelo cliente, que cai no diretorio de uploads
  3. Varredura sob demanda de um caminho informado

As tres desembocam no mesmo staging, entao e um codigo so com tres gatilhos.

Este provider nao busca: a biblioteca ja importada e consultada pelo catalogo,
nao por ele. Ele resolve caminhos e entrega arquivos.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Iterator

from .base import API_VERSION, Candidate, Capabilities, ProviderError

AUDIO_EXT = {".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".wma", ".aiff"}


class LocalFilesProvider:
    name = "local"
    api_version = API_VERSION
    capabilities = Capabilities(
        can_search=False,
        can_resolve_url=True,
        # Caminho do Windows, caminho POSIX ou file://
        url_patterns=[r"^file://", r"^[a-zA-Z]:[\\/]", r"^/"],
        config_keys=["watch_folder"],
    )

    def __init__(self, watch_folder: str | Path | None = None):
        self.watch_folder = Path(watch_folder) if watch_folder else None

    # -- contrato -----------------------------------------------------------

    def search(self, query: str, limit: int = 20) -> list[Candidate]:
        return []

    def resolve(self, url: str) -> Candidate | None:
        path = Path(url[7:] if url.startswith("file://") else url)
        if not path.is_file() or path.suffix.lower() not in AUDIO_EXT:
            return None
        return self._candidate(path)

    def fetch(self, candidate: Candidate, staging: Path) -> Path:
        """
        Copia para o staging. Nunca trabalha sobre o arquivo original.

        O original pode ser a unica copia que a pessoa tem, e o pipeline mexe,
        converte e as vezes falha no meio.
        """
        if candidate.local_path is None:
            raise ProviderError("candidato local sem caminho")
        src = candidate.local_path
        if not src.is_file():
            raise ProviderError(f"sumiu do disco: {src}")
        staging.mkdir(parents=True, exist_ok=True)
        dest = staging / src.name
        shutil.copy2(src, dest)
        return dest

    # -- varredura ----------------------------------------------------------

    def scan(self, folder: str | Path, recursive: bool = True) -> list[Candidate]:
        root = Path(folder)
        if not root.is_dir():
            raise ProviderError(f"nao e um diretorio: {root}")
        it: Iterator[Path] = root.rglob("*") if recursive else root.glob("*")
        found = [p for p in it if p.is_file() and p.suffix.lower() in AUDIO_EXT]
        return [self._candidate(p) for p in sorted(found)]

    def scan_watch_folder(self) -> list[Candidate]:
        if self.watch_folder is None or not self.watch_folder.is_dir():
            return []
        return self.scan(self.watch_folder)

    # -- interno ------------------------------------------------------------

    def _candidate(self, path: Path) -> Candidate:
        """
        Titulo e artista saem do nome do arquivo apenas como chute inicial.

        Quem decide de verdade e a etapa de fingerprint mais MusicBrainz. Um
        arquivo chamado track07.mp3 precisa terminar na biblioteca com metadado
        correto igual a uma faixa vinda do Jamendo, senao cada fonte produz uma
        qualidade de catalogo diferente.
        """
        stem = path.stem
        artist, title = None, stem
        for sep in (" - ", " _ ", " – "):
            if sep in stem:
                a, _, t = stem.partition(sep)
                if a.strip() and t.strip():
                    artist, title = a.strip(), t.strip()
                break
        return Candidate(
            provider=self.name,
            external_id=str(path.resolve()),
            title=title,
            artist=artist,
            audio_format=path.suffix.lstrip(".").lower(),
            license="user-provided",
            local_path=path,
            may_fetch=True,
        )


def build(config: dict) -> LocalFilesProvider:
    return LocalFilesProvider(config.get("watch_folder"))


PROVIDER = LocalFilesProvider()
