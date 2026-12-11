"""
ingest/fingerprint.py - Identificacao acustica.

Resolve o caso do arquivo chamado track07.mp3 com tag vazia: o fingerprint
acustico identifica a gravacao independente de nome, tag e formato, e o
MusicBrainz devolve titulo, artista e ano canonicos.

Tambem e o unico jeito de pegar a mesma musica importada de duas fontes em
formatos diferentes, que o hash de PCM nao alcanca.

Degradacao graciosa e deliberada: sem fpcalc instalado ou sem rede, a funcao
devolve None e a ingestao segue com o que as tags e o nome do arquivo deram.
Identificacao e melhoria de catalogo, nao requisito para cantar.
"""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

ACOUSTID_URL = "https://api.acoustid.org/v2/lookup"
USER_AGENT = "karaoke-local/0.1"


@dataclass
class Fingerprint:
    fingerprint: str
    duration: int


@dataclass
class Identification:
    acoustid: str | None = None
    mbid: str | None = None
    title: str | None = None
    artist: str | None = None
    score: float = 0.0


def available() -> bool:
    return shutil.which("fpcalc") is not None


def compute(path: Path, timeout: int = 60) -> Fingerprint | None:
    """Roda o fpcalc do Chromaprint. Devolve None se nao estiver instalado."""
    exe = shutil.which("fpcalc")
    if exe is None:
        log.info("fpcalc ausente: seguindo sem fingerprint acustico")
        return None
    try:
        out = subprocess.run(
            [exe, "-json", str(path)],
            capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        log.warning("fpcalc estourou o tempo em %s", path.name)
        return None
    if out.returncode != 0:
        log.warning("fpcalc falhou em %s: %s", path.name, out.stderr.strip()[:200])
        return None
    try:
        data = json.loads(out.stdout)
        return Fingerprint(data["fingerprint"], int(data["duration"]))
    except (json.JSONDecodeError, KeyError, ValueError) as e:
        log.warning("saida do fpcalc ilegivel: %s", e)
        return None


def identify(fp: Fingerprint, api_key: str, timeout: int = 15) -> Identification | None:
    """
    Consulta o AcoustID. Exige chave de API gratuita de acoustid.org.

    Pega so o melhor resultado: para karaoke nao interessa qual edicao do album
    e, interessa titulo e artista certos.
    """
    if not api_key:
        return None
    try:
        import urllib.parse
        import urllib.request

        body = urllib.parse.urlencode({
            "client": api_key,
            "duration": fp.duration,
            "fingerprint": fp.fingerprint,
            "meta": "recordings",
        }).encode()
        req = urllib.request.Request(
            ACOUSTID_URL, data=body, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode())
    except Exception as e:
        log.warning("acoustid indisponivel: %s", e)
        return None

    if data.get("status") != "ok" or not data.get("results"):
        return None

    best = max(data["results"], key=lambda r: r.get("score", 0))
    ident = Identification(acoustid=best.get("id"), score=float(best.get("score", 0)))
    recordings = best.get("recordings") or []
    if recordings:
        rec = recordings[0]
        ident.mbid = rec.get("id")
        ident.title = rec.get("title")
        artists = rec.get("artists") or []
        if artists:
            ident.artist = artists[0].get("name")
    return ident


def best_metadata(
    ident: Identification | None,
    tags: dict[str, str | None],
    guess: dict[str, str | None],
    min_score: float = 0.7,
) -> dict[str, str | None]:
    """
    Decide de onde vem titulo e artista.

    Ordem: fingerprint confiavel, depois tags do arquivo, depois chute do nome.
    O limiar existe porque um match fraco do AcoustID e pior que a tag que a
    pessoa ja tinha: trocar metadado correto por palpite irrita mais do que
    ajuda.
    """
    out: dict[str, str | None] = {"title": None, "artist": None}
    if ident and ident.score >= min_score:
        out["title"] = ident.title
        out["artist"] = ident.artist
    for src in (tags, guess):
        for k in out:
            if not out[k]:
                out[k] = src.get(k)
    return out
