"""
providers/youtube.py - Busca e download no YouTube por uma API local em Go.

A API e a api-golang-music-download-youtube (github.com/marcosoleniuk),
instalada pelo usuario na mesma maquina. Ela guarda a chave da YouTube Data
API e faz o download com yt-dlp + ffmpeg. Este provider so conversa com ela por
HTTP; nao fala com o YouTube direto e nao conhece a chave do Google.

Configuracao: o endereco da API (ex.: http://localhost:8090), vindo das
configuracoes do app. Sem endereco o provider existe mas nao busca.

DECISAO DO USUARIO (11/12/2026), contra a recomendacao de PROJETO.md 5.4:
- os termos do YouTube proibem download por fora da plataforma;
- o audio e lossy (Opus ~160 kbps reconvertido para MP3), pior para Demucs e
  CREPE do que FLAC do Jamendo;
- a API Go nao informa licenca nem permissao de download por video.
O usuario pediu que todo resultado seja baixavel, para uso pessoal. Por isso
may_fetch=True sempre e a licenca e gravada como LICENSE_UNKNOWN, sem
inventar Creative Commons ou dominio publico.

Endpoints usados (lidos do codigo da API, handlers/search.go e convert.go):
  GET /search?q=...&max_results=N
      -> {"error": bool, "message": str, "results": [{"id", "channel",
          "title", "full_link", "duracao": "HH:MM:SS", "publicado_em"}]}
  GET /convert?youtubelink=URL&format=mp3
      -> {"error": bool, "message": str, "file": "/download/<nome>.mp3"}
  GET /download/<nome>.mp3 -> o arquivo
"""

from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

from . import net
from .base import API_VERSION, Candidate, Capabilities, NotPermitted, ProviderError

# A API nao devolve licenca. Texto explicito para o .source.json e para a tela
# nao darem a impressao de que a faixa foi verificada.
LICENSE_UNKNOWN = "YouTube (licenca nao verificada, uso pessoal)"

# A API Go aceita qualquer max_results, mas cada resultado custa uma chamada
# extra a Data API (videos.list). 15 deixa ~60 buscas/dia na cota gratuita.
MAX_RESULTS = 15

# /convert so responde depois que o yt-dlp baixou e converteu. Musica de 4 min
# levou ~20 s no teste de 11/12/2026; video longo pode passar de minutos.
CONVERT_TIMEOUT = 600

_ID_RE = re.compile(r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/)|youtu\.be/)([\w-]{11})")


def _seconds(hms: str | None) -> float | None:
    try:
        parts = [int(x) for x in (hms or "").split(":")]
    except ValueError:
        return None
    if not parts:
        return None
    s = 0
    for p in parts:
        s = s * 60 + p
    return float(s) or None


def _split_title(title: str, channel: str) -> tuple[str, str]:
    """Titulo no YouTube costuma ser 'Artista - Musica (Lyrics)'. O canal muitas
    vezes e um repostador ('Love Lyrice'), entao so serve de artista quando o
    titulo nao traz um."""
    t = re.sub(r"\s*[\(\[][^)\]]*(lyric|letra|official|oficial|audio|video|clipe|hd|4k)[^)\]]*[\)\]]",
               "", title or "", flags=re.I).strip()
    if " - " in t:
        artist, song = t.split(" - ", 1)
        return artist.strip(), song.strip()
    return (channel or "").removesuffix(" - Topic").strip(), t


class YoutubeProvider:
    name = "youtube"
    api_version = API_VERSION

    def __init__(self, api_url: str | None = None) -> None:
        self.api_url = (api_url or "").strip().rstrip("/")
        self.capabilities = Capabilities(
            can_search=bool(self.api_url),
            can_resolve_url=bool(self.api_url),
            url_patterns=[_ID_RE.pattern],
            config_keys=["api_url"],
        )

    def _get(self, path: str, params: dict, timeout: int = net.TIMEOUT) -> dict:
        if not self.api_url:
            raise ProviderError("YouTube sem endereco da API")
        try:
            data = net.get_json(self.api_url + path, params, timeout=timeout)
        except net.NetError as e:
            raise ProviderError(f"API do YouTube indisponivel em {self.api_url} ({e})") from e
        if not isinstance(data, dict):
            raise ProviderError("API do YouTube respondeu em formato inesperado")
        if data.get("error"):
            raise ProviderError(data.get("message") or "API do YouTube recusou o pedido")
        return data

    def _candidate(self, r: dict) -> Candidate:
        vid = str(r.get("id") or "")
        artist, title = _split_title(r.get("title") or "", r.get("channel") or "")
        return Candidate(
            provider=self.name, external_id=vid, title=title or None, artist=artist or None,
            duration_s=_seconds(r.get("duracao")), license=LICENSE_UNKNOWN,
            audio_format="mp3",
            source_url=r.get("full_link") or f"https://youtube.com/watch?v={vid}",
            thumbnail_url=f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else None,
            may_fetch=True,     # escolha do usuario, ver docstring do modulo
        )

    def search(self, query: str, limit: int = 20) -> list[Candidate]:
        if not query.strip() or not self.api_url:
            return []
        data = self._get("/search", {"q": query, "max_results": min(limit, MAX_RESULTS)})
        return [self._candidate(r) for r in (data.get("results") or []) if r.get("id")]

    def resolve(self, url: str) -> Candidate | None:
        m = _ID_RE.search(url or "")
        if not m or not self.api_url:
            return None
        vid = m.group(1)
        # A API nao tem consulta por id; buscar pelo id devolve o proprio video
        # primeiro na pratica. Se nao vier, segue sem titulo: o fingerprint resolve.
        try:
            for r in self._get("/search", {"q": vid, "max_results": 3}).get("results") or []:
                if r.get("id") == vid:
                    return self._candidate(r)
        except ProviderError:
            pass
        return self._candidate({"id": vid})

    def fetch(self, candidate: Candidate, staging: Path) -> Path:
        if not candidate.may_fetch or not candidate.source_url:
            raise NotPermitted("a fonte não autoriza download desta faixa")
        data = self._get("/convert", {"youtubelink": candidate.source_url, "format": "mp3"},
                         timeout=CONVERT_TIMEOUT)
        rel = data.get("file") or ""
        if not rel.startswith("/download/"):
            raise ProviderError("API do YouTube nao devolveu o arquivo convertido")
        url = self.api_url + urllib.parse.quote(rel)
        try:
            return net.download(url, Path(staging) / f"youtube-{candidate.external_id}.mp3")
        except net.NetError as e:
            raise ProviderError(f"falha ao baixar da API do YouTube ({e})") from e


def build(config: dict) -> YoutubeProvider:
    return YoutubeProvider(config.get("api_url"))
