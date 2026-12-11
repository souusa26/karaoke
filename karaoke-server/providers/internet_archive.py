"""
providers/internet_archive.py - Busca e download no Internet Archive.

Sem chave. So entram itens com licenca declarada (licenseurl), para ficar no
espirito da decisao 5.4 do PROJETO.md: dominio publico e Creative Commons. A
licenca e a declarada por quem subiu o item; vai na tela, nao e verificada.

Um item do Archive costuma ser um album. A busca devolve faixas: para os
primeiros itens, le a lista de arquivos e oferece as faixas de audio, com as
que batem com o texto buscado primeiro.
"""

from __future__ import annotations

import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

from . import net
from .base import API_VERSION, Candidate, Capabilities, ProviderError

SEARCH = "https://archive.org/advancedsearch.php"
META = "https://archive.org/metadata/"
DOWNLOAD = "https://archive.org/download/"

# Preferencia de formato: sem perda primeiro (melhor para o Demucs, 5.4)
FORMATS = ["Flac", "VBR MP3", "MP3", "256Kbps MP3", "128Kbps MP3", "Ogg Vorbis"]
ITEMS = 8
TRACKS_PER_ITEM = 3


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def _words(s: str) -> set[str]:
    return {w for w in re.split(r"[^a-z0-9]+", _norm(s)) if len(w) > 2}


def _license_label(url: str) -> str:
    u = (url or "").lower()
    if "publicdomain" in u:
        return "domínio público"
    m = re.search(r"licenses/([a-z\-]+)/", u)
    return f"CC {m.group(1).upper()}" if m else "licença declarada"


class InternetArchiveProvider:
    name = "internet_archive"
    api_version = API_VERSION
    capabilities = Capabilities(
        can_search=True,
        can_resolve_url=True,
        url_patterns=[r"^https?://(www\.)?archive\.org/(details|download)/"],
    )

    def search(self, query: str, limit: int = 20) -> list[Candidate]:
        q = query.replace('"', " ").strip()
        if not q:
            return []
        data = net.get_json(SEARCH, {
            "q": f"({q}) AND mediatype:audio AND licenseurl:*",
            "fl[]": ["identifier", "title", "creator", "licenseurl"],
            "rows": ITEMS, "output": "json",
        })
        docs = data.get("response", {}).get("docs", [])
        want = _words(q)
        with ThreadPoolExecutor(max_workers=4) as ex:
            lists = list(ex.map(lambda d: self._tracks(d, want), docs))
        out = [c for lst in lists for c in lst]
        # faixas cujo titulo bate com a busca primeiro, preservando a ordem do Archive
        out.sort(key=lambda c: -len(want & _words(f"{c.title} {c.artist}")))
        return out[:limit]

    def _tracks(self, doc: dict, want: set[str]) -> list[Candidate]:
        ident = doc["identifier"]
        try:
            meta = net.get_json(META + quote(ident))
        except net.NetError:
            return []
        lic_url = (meta.get("metadata", {}).get("licenseurl") or doc.get("licenseurl") or "")
        creator = doc.get("creator") or meta.get("metadata", {}).get("creator") or ""
        if isinstance(creator, list):
            creator = ", ".join(creator)
        files = [f for f in meta.get("files", []) if f.get("format") in FORMATS]
        # uma entrada por faixa: o mesmo audio em varios formatos vira um so
        by_track: dict[str, dict] = {}
        for f in files:
            key = Path(f["name"]).stem
            cur = by_track.get(key)
            if cur is None or FORMATS.index(f["format"]) < FORMATS.index(cur["format"]):
                by_track[key] = f
        tracks = list(by_track.values())
        tracks.sort(key=lambda f: -len(want & _words(f.get("title") or f["name"])))
        out = []
        for f in tracks[:TRACKS_PER_ITEM]:
            try:
                dur = float(f.get("length") or 0) or None
            except ValueError:
                dur = None      # alguns itens trazem "3:45" em vez de segundos
            out.append(Candidate(
                provider=self.name,
                external_id=f"{ident}/{f['name']}",
                title=f.get("title") or Path(f["name"]).stem,
                artist=creator or None,
                duration_s=dur,
                license=_license_label(lic_url),
                audio_format=f["format"],
                source_url=DOWNLOAD + quote(ident) + "/" + quote(f["name"]),
                may_fetch=True,
            ))
        return out

    def resolve(self, url: str) -> Candidate | None:
        m = re.search(r"archive\.org/(?:details|download)/([^/?#]+)", url)
        if not m:
            return None
        found = self._tracks({"identifier": m.group(1)}, set())
        return found[0] if found else None

    def fetch(self, candidate: Candidate, staging: Path) -> Path:
        if not candidate.source_url:
            raise ProviderError("faixa sem endereço de download")
        name = Path(candidate.external_id or "faixa").name
        return net.download(candidate.source_url, Path(staging) / name)


PROVIDER = InternetArchiveProvider()
