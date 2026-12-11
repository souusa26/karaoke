"""
providers/jamendo.py - Busca e download no Jamendo (API v3.0).

Precisa de client_id, gratuito, criado pelo usuario em devportal.jamendo.com.
Sem ele o provider existe mas nao busca, e a tela diz o que falta.

Campos usados (PROJETO.md 5.4): audiodownload_allowed diz se o artista
autoriza download; quando e falso, audiodownload vem vazio. audiodlformat=flac
pede o arquivo sem perda.

ATENCAO: escrito pela documentacao da API. Nao foi testado contra a API real
porque nao havia client_id na data da escrita (10/12/2026).
"""

from __future__ import annotations

from pathlib import Path

from . import net
from .base import API_VERSION, Candidate, Capabilities, NotPermitted, ProviderError

TRACKS = "https://api.jamendo.com/v3.0/tracks/"


def _license_label(url: str) -> str:
    u = (url or "").lower()
    for k in ("by-nc-nd", "by-nc-sa", "by-nd", "by-sa", "by-nc", "by"):
        if f"/{k}/" in u:
            return f"CC {k.upper()}"
    return "Creative Commons"


class JamendoProvider:
    name = "jamendo"
    api_version = API_VERSION

    def __init__(self, client_id: str | None = None) -> None:
        self.client_id = (client_id or "").strip()
        self.capabilities = Capabilities(
            can_search=bool(self.client_id),
            can_resolve_url=bool(self.client_id),
            url_patterns=[r"^https?://(www\.)?jamendo\.com/track/(\d+)"],
            config_keys=["client_id"],
        )

    def _query(self, **params) -> list[dict]:
        if not self.client_id:
            raise ProviderError("Jamendo sem client_id")
        data = net.get_json(TRACKS, {"client_id": self.client_id, "format": "json",
                                     "audiodlformat": "flac", **params})
        head = data.get("headers", {})
        if head.get("status") not in (None, "success"):
            raise ProviderError(head.get("error_message") or "Jamendo recusou a consulta")
        return data.get("results", [])

    def _candidate(self, r: dict) -> Candidate:
        allowed = bool(r.get("audiodownload_allowed")) and bool(r.get("audiodownload"))
        return Candidate(
            provider=self.name, external_id=str(r.get("id")),
            title=r.get("name"), artist=r.get("artist_name"),
            duration_s=float(r["duration"]) if r.get("duration") else None,
            license=_license_label(r.get("license_ccurl", "")),
            audio_format="flac", source_url=r.get("audiodownload") or None,
            thumbnail_url=r.get("image") or r.get("album_image") or None,
            may_fetch=allowed,
        )

    def search(self, query: str, limit: int = 20) -> list[Candidate]:
        if not self.client_id or not query.strip():
            return []
        return [self._candidate(r) for r in self._query(search=query, limit=min(limit, 50))]

    def resolve(self, url: str) -> Candidate | None:
        import re
        m = re.search(r"jamendo\.com/track/(\d+)", url)
        if not m or not self.client_id:
            return None
        res = self._query(id=m.group(1))
        return self._candidate(res[0]) if res else None

    def fetch(self, candidate: Candidate, staging: Path) -> Path:
        if not candidate.may_fetch or not candidate.source_url:
            raise NotPermitted("o artista não autoriza download desta faixa")
        return net.download(candidate.source_url, Path(staging) / f"jamendo-{candidate.external_id}.flac")


def build(config: dict) -> JamendoProvider:
    return JamendoProvider(config.get("client_id"))
