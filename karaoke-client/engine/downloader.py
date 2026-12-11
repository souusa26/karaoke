"""Busca e download pelo nome da musica, em modo local.

Fontes: so o YouTube, por uma API local em Go (providers/youtube.py), desde
11/12/2026 a pedido do usuario. Internet Archive e Jamendo continuam no
projeto, desligados em registry.BUILTIN. Historico: Internet Archive (sem chave, so itens com licenca declarada) e
Jamendo (com client_id do usuario). Escolha do usuario em 10/12/2026, dentro
da decisao 5.4 do PROJETO.md. Em 11/12/2026 o usuario acrescentou o YouTube,
por uma API local em Go (providers/youtube.py), sabendo dos termos de uso e da
perda de qualidade; so busca se o endereco da API estiver configurado.

Fluxo: busca -> o usuario escolhe -> baixa para musicas/ com nome
"Artista - Titulo" e um .source.json ao lado (fonte, licenca) -> preparo
(Demucs, CREPE, letra sincronizada) -> banner. Tudo automatico depois do
clique.
"""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .preparer import INBOX
from .remote import Candidate, NotPermitted, ProviderError, net, registry

PROVIDER_LABEL = {"internet_archive": "Internet Archive", "jamendo": "Jamendo", "youtube": "YouTube"}

# Desde 11/12/2026 o YouTube e a unica fonte de busca (registry.BUILTIN). Sem
# endereco salvo, assume a API Go instalada na porta 8090 desta maquina.
DEFAULT_YOUTUBE_API = "http://localhost:8090"


def _safe(s: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", s or "").strip()[:80] or "musica"


class Downloader:
    def __init__(self, jamendo_client_id: str = "", youtube_api_url: str = "") -> None:
        self._jamendo = jamendo_client_id or ""
        self._youtube = youtube_api_url or ""
        self.reg = registry(self._jamendo, self._youtube)
        self._cands: dict[str, Candidate] = {}
        self._lock = threading.Lock()

    def set_jamendo(self, client_id: str) -> None:
        self._jamendo = client_id or ""
        self.reg = registry(self._jamendo, self._youtube)

    def set_youtube(self, api_url: str) -> None:
        self._youtube = api_url or ""
        self.reg = registry(self._jamendo, self._youtube)

    def sources(self) -> list[str]:
        return [PROVIDER_LABEL.get(p.name, p.name) for p in self.reg.searchable()]

    def search(self, query: str, limit: int = 12) -> tuple[list[dict], list[str]]:
        """Busca em todas as fontes em paralelo. Uma fonte fora do ar vira
        aviso, nao derruba as outras."""
        provs = self.reg.searchable()
        errors: list[str] = []

        def one(p):
            try:
                return p.search(query, limit)
            except Exception as e:  # rede, API mudou, chave errada
                errors.append(f"{PROVIDER_LABEL.get(p.name, p.name)}: {e}")
                return []

        with ThreadPoolExecutor(max_workers=max(1, len(provs))) as ex:
            found = [c for lst in ex.map(one, provs) for c in lst]
        out = []
        with self._lock:
            for c in found:
                key = f"{c.provider}:{c.external_id}"
                self._cands[key] = c
                out.append({
                    "key": key, "title": c.title or "", "artist": c.artist or "",
                    "duration": c.duration_s or 0, "license": c.license,
                    "source": PROVIDER_LABEL.get(c.provider, c.provider),
                    "format": c.audio_format or "", "allowed": bool(c.may_fetch),
                })
        return out, errors

    def candidate(self, key: str) -> Candidate | None:
        with self._lock:
            return self._cands.get(key)

    def download(self, key: str) -> tuple[Path, str, str]:
        """Baixa para musicas/. Devolve (arquivo, artista, titulo)."""
        c = self.candidate(key)
        if c is None:
            raise ProviderError("resultado expirou; busque de novo")
        if not c.may_fetch:
            raise NotPermitted("a fonte não autoriza download desta faixa")
        p = self.reg.get(c.provider)
        tmp_dir = INBOX / "_baixando"
        got = p.fetch(c, tmp_dir)
        name = _safe(f"{c.artist} - {c.title}" if c.artist else (c.title or got.stem))
        dest = INBOX / f"{name}{got.suffix.lower()}"
        n = 2
        while dest.exists():
            dest = INBOX / f"{name} ({n}){got.suffix.lower()}"
            n += 1
        got.replace(dest)
        try:
            tmp_dir.rmdir()          # so sai se estiver vazia (outro download em curso fica)
        except OSError:
            pass
        dest.with_name(dest.name + ".source.json").write_text(json.dumps({
            "provider": c.provider, "external_id": c.external_id, "title": c.title,
            "artist": c.artist, "license": c.license, "source_url": c.source_url,
        }, ensure_ascii=False, indent=1), encoding="utf-8")
        return dest, c.artist or "", c.title or ""


__all__ = ["Downloader", "net"]
