"""Banner (capa) de cada musica, automatico.

Escolha do usuario (10/12/2026): MusicBrainz + Cover Art Archive primeiro,
Deezer como reserva. Sai so artista e titulo, nada do usuario. Resultado em
banner.jpg dentro do pacote, com a origem em banner.json.

MusicBrainz pede no maximo 1 consulta por segundo e responde 503 quando esta
ocupado (aconteceu no primeiro teste); nesse caso vai direto para o Deezer.
"""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote

from .remote import net

MB = "https://musicbrainz.org/ws/2/recording"
CAA = "https://coverartarchive.org/release/{}/front-500"
DEEZER = "https://api.deezer.com/search"

_mb_lock = threading.Lock()
_mb_last = 0.0


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _base_title(t: str) -> str:
    """'Dengo (Ao Vivo)' -> 'Dengo': o MusicBrainz casa melhor sem o adendo."""
    return re.sub(r"\s*[\(\[].*?[\)\]]\s*", " ", t).strip() or t


def _mb_wait() -> None:
    global _mb_last
    with _mb_lock:
        dt = time.time() - _mb_last
        if dt < 1.1:
            time.sleep(1.1 - dt)
        _mb_last = time.time()


def from_musicbrainz(artist: str, title: str, exact: bool) -> tuple[bytes, str] | None:
    """exact: so aceita gravacao com o titulo inteiro ('Dengo (Ao Vivo)').
    Sem isso, a versao de estudio leva a capa do album errado (medido)."""
    q = f'recording:"{_base_title(title)}" AND artist:"{artist}"'
    data = None
    for attempt in range(2):          # 503 = "ocupado": uma segunda chance, sem insistir
        _mb_wait()
        try:
            data = net.get_json(MB, {"fmt": "json", "limit": 25, "query": q},
                                headers={"Accept": "application/json"})
            break
        except net.NetError as e:
            if "503" not in str(e) or attempt:
                raise
            time.sleep(2.0)
    a, t = _norm(artist), _norm(title)
    releases: list[str] = []
    for r in data.get("recordings", []):
        if int(r.get("score", 0)) < 85:
            continue
        credit = " ".join(c.get("name", "") for c in r.get("artist-credit", []))
        if a not in _norm(credit):
            continue
        if exact and _norm(r.get("title", "")) != t:
            continue
        for rel in r.get("releases", []):
            if rel["id"] not in releases:
                releases.append(rel["id"])
    for rid in releases[:4]:
        try:
            img = net.get(CAA.format(rid))
            if len(img) > 2000:
                return img, f"Cover Art Archive (release {rid})"
        except net.NetError:
            continue        # 404: esse lancamento nao tem capa
    return None


def from_deezer(artist: str, title: str, exact: bool) -> tuple[bytes, str] | None:
    # A busca por campos (artist:"" track:"") as vezes volta vazia para o que a
    # busca simples acha (medido com "Xamego"): tenta as duas.
    data = net.get_json(DEEZER, {"limit": 15, "q": f'artist:"{artist}" track:"{_base_title(title)}"'})
    if not data.get("data"):
        data = net.get_json(DEEZER, {"limit": 15, "q": f"{artist} {_base_title(title)}"})
    a, t, tb = _norm(artist), _norm(title), _norm(_base_title(title))
    best, best_score = None, -1
    for x in data.get("data", []):
        if a not in _norm(x.get("artist", {}).get("name", "")):
            continue
        xt = _norm(x.get("title", ""))
        score = 2 if xt == t else 1 if tb in xt else 0
        if score == 0:
            continue
        # entre os de mesmo titulo, o album com o nome da musica (o original)
        # antes de coletaneas
        bonus = 0.5 if _norm(x.get("album", {}).get("title", "")) == tb else 0
        if score + bonus > best_score:
            best, best_score = x, score + bonus
    if not best or (exact and best_score < 2):
        return None
    url = best.get("album", {}).get("cover_xl") or best.get("album", {}).get("cover_big")
    if not url:
        return None
    return net.get(url), f"Deezer (álbum {best['album'].get('title', '')})"


def fetch_banner(pkg: Path, artist: str, title: str) -> str | None:
    """Baixa a capa para pkg/banner.jpg. Devolve a origem, ou None se nao achou."""
    if not artist or not title:
        return None
    errors = []
    # Titulo exato nas duas fontes antes de aceitar um parecido em qualquer uma
    attempts = [(from_musicbrainz, True), (from_deezer, True),
                (from_musicbrainz, False), (from_deezer, False)]
    if _norm(_base_title(title)) == _norm(title):
        attempts = [(from_musicbrainz, True), (from_deezer, True)]   # sem adendo: exato basta
    mb_down = False
    for fn, exact in attempts:
        if fn is from_musicbrainz and mb_down:
            continue
        try:
            got = fn(artist, title, exact)
        except net.NetError as e:
            errors.append(f"{fn.__name__}: {e}")
            mb_down = mb_down or fn is from_musicbrainz
            continue
        if got:
            img, source = got
            tmp = pkg / "banner.jpg.part"
            tmp.write_bytes(img)
            tmp.replace(pkg / "banner.jpg")
            (pkg / "banner.json").write_text(json.dumps(
                {"source": source, "artist": artist, "title": title, "fetched_at": time.time()},
                ensure_ascii=False, indent=1), encoding="utf-8")
            return source
    (pkg / "banner.json").write_text(json.dumps(
        {"source": None, "errors": errors, "artist": artist, "title": title,
         "fetched_at": time.time()}, ensure_ascii=False, indent=1), encoding="utf-8")
    return None


def needs_banner(pkg: Path, retry_after_s: float = 24 * 3600) -> bool:
    """Sem banner e sem tentativa recente (nao insiste a cada abertura)."""
    if (pkg / "banner.jpg").exists():
        return False
    info = pkg / "banner.json"
    if info.exists():
        try:
            t = json.loads(info.read_text(encoding="utf-8")).get("fetched_at", 0)
            return time.time() - t > retry_after_s
        except (OSError, ValueError):
            return True
    return True
