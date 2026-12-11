"""
providers/registry.py - Descoberta e roteamento de fontes.

Carrega os providers embutidos e tambem qualquer modulo solto em _contrib/,
varrido na inicializacao. Preferi varredura de diretorio a entry points do
setuptools: para projeto pessoal, acrescentar uma fonte deve ser copiar um
arquivo, nao reinstalar pacote.

Um provider escrito contra contrato antigo falha de forma visivel, com aviso no
log, em vez de quebrar silenciosamente mais adiante.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
import re
from pathlib import Path

from .base import API_VERSION, AudioSource, Candidate

log = logging.getLogger(__name__)

# 11/12/2026: a pedido do usuario, a busca na internet usa so o YouTube (API
# local em Go). jamendo.py e internet_archive.py continuam no projeto; para
# religar, basta voltar os nomes para esta lista.
BUILTIN = ["local_files", "youtube"]


class Registry:
    def __init__(self) -> None:
        self._providers: dict[str, AudioSource] = {}

    # -- carga --------------------------------------------------------------

    def register(self, provider: AudioSource) -> bool:
        version = getattr(provider, "api_version", None)
        if version != API_VERSION:
            log.warning(
                "provider %s ignorado: api_version %s, esperado %s",
                getattr(provider, "name", provider), version, API_VERSION,
            )
            return False
        self._providers[provider.name] = provider
        return True

    def load_builtin(self, config: dict | None = None) -> None:
        config = config or {}
        for mod_name in BUILTIN:
            try:
                mod = importlib.import_module(f"providers.{mod_name}")
            except ImportError as e:
                log.warning("provider embutido %s indisponivel: %s", mod_name, e)
                continue
            self._install(mod, config, mod_name)

    def load_contrib(self, folder: Path, config: dict | None = None) -> None:
        if not folder.is_dir():
            return
        config = config or {}
        for path in sorted(folder.glob("*.py")):
            if path.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"_contrib_{path.stem}", path)
                if spec is None or spec.loader is None:
                    continue
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
            except Exception as e:
                log.warning("falha carregando %s: %s", path.name, e)
                continue
            self._install(mod, config, path.stem)

    def _install(self, mod, config: dict, label: str) -> None:
        provider = getattr(mod, "PROVIDER", None)
        if provider is None:
            factory = getattr(mod, "build", None)
            if callable(factory):
                try:
                    provider = factory(config.get(label, {}))
                except Exception as e:
                    log.warning("build() de %s falhou: %s", label, e)
                    return
        if provider is None:
            log.warning("%s nao expoe PROVIDER nem build()", label)
            return
        self.register(provider)

    # -- uso ----------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._providers)

    def names(self) -> list[str]:
        return sorted(self._providers)

    def get(self, name: str) -> AudioSource | None:
        return self._providers.get(name)

    def searchable(self) -> list[AudioSource]:
        return [p for p in self._providers.values() if p.capabilities.can_search]

    def route_url(self, url: str) -> AudioSource | None:
        """Descobre qual provider sabe tratar um link colado."""
        for p in self._providers.values():
            if not p.capabilities.can_resolve_url:
                continue
            for pattern in p.capabilities.url_patterns:
                if re.search(pattern, url, re.I):
                    return p
        return None

    def search_all(self, query: str, limit: int = 20) -> list[Candidate]:
        """
        Busca em todas as fontes que sabem buscar.

        Uma fonte que explode nao pode derrubar a busca inteira: numa festa, o
        Jamendo fora do ar nao deve impedir alguem de achar o que ja esta na
        biblioteca local.
        """
        out: list[Candidate] = []
        for p in self.searchable():
            try:
                out.extend(p.search(query, limit))
            except Exception as e:
                log.warning("busca em %s falhou: %s", p.name, e)
        return out
