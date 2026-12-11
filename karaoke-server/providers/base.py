"""
providers/base.py - Contrato das fontes de musica.

O ponto de extensao nao e "provider de busca", e "qualquer coisa que produza um
arquivo de audio mais metadados candidatos". Isso acomoda arquivo local, API de
hoje e API de amanha sem caso especial em lugar nenhum: tudo desemboca no mesmo
staging e passa pela mesma normalizacao.

Um provider que nao busca, como o de arquivos locais, declara can_search=False
e a interface simplesmente nao oferece a caixa de busca para ele.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

API_VERSION = 1


@dataclass
class Candidate:
    """Uma musica que pode entrar na biblioteca, de qualquer origem."""

    provider: str
    external_id: str | None = None
    title: str | None = None          # pode vir vazio: o fingerprint resolve
    artist: str | None = None
    duration_s: float | None = None
    license: str = "unknown"
    audio_format: str | None = None
    source_url: str | None = None
    thumbnail_url: str | None = None
    local_path: Path | None = None    # preenchido por fontes locais

    # So faz sentido em fonte remota. Arquivo local entra sempre liberado.
    # A guarda fica na camada de ingestao e nao na interface, para nao depender
    # de alguem lembrar de olhar o selo de licenca na tela.
    may_fetch: bool = True

    def needs_fetch(self) -> bool:
        return self.local_path is None

    def display(self) -> str:
        who = self.artist or "?"
        return f"{who} - {self.title or 'sem titulo'}"


@dataclass
class Capabilities:
    can_search: bool = False
    can_resolve_url: bool = False
    url_patterns: list[str] = field(default_factory=list)   # regex
    config_keys: list[str] = field(default_factory=list)    # a UI se monta sozinha


@runtime_checkable
class AudioSource(Protocol):
    name: str
    api_version: int
    capabilities: Capabilities

    def search(self, query: str, limit: int = 20) -> list[Candidate]: ...
    def resolve(self, url: str) -> Candidate | None: ...
    def fetch(self, candidate: Candidate, staging: Path) -> Path: ...


class ProviderError(RuntimeError):
    pass


class NotPermitted(ProviderError):
    """Levantada quando a fonte nao autoriza download daquela faixa."""
