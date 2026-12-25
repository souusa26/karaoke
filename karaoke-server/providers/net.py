"""
providers/net.py - HTTP de saida das fontes remotas, so biblioteca padrao.

Uma particularidade medida em 10/12/2026: o archive.org entrega a cadeia de
certificados terminando numa raiz antiga do GoDaddy, e o OpenSSL do Python
3.13 (modo estrito ligado por padrao) recusa essa raiz. O curl.exe do Windows
valida a mesma cadeia pelo repositorio de certificados do sistema e aceita.

Por isso: tenta urllib com verificacao normal; se a falha for de verificacao
de certificado, repete pelo curl.exe do Windows, que tambem verifica (nada de
desligar verificacao). Fora do Windows, a falha sobe como erro.
"""

from __future__ import annotations

import json
import shutil
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

# Nome generico de proposito: nenhum dado do usuario sai daqui.
USER_AGENT = "KaraokeLocal/0.1"
TIMEOUT = 20

_CURL = shutil.which("curl.exe") or (r"C:\Windows\System32\curl.exe"
                                     if Path(r"C:\Windows\System32\curl.exe").exists() else None)


class NetError(RuntimeError):
    pass


def _is_cert_error(e: BaseException) -> bool:
    r = getattr(e, "reason", e)
    return isinstance(r, ssl.SSLCertVerificationError)


def _curl(url: str, headers: dict[str, str], dest: Path | None, timeout: int) -> bytes:
    if not _CURL:
        raise NetError("certificado do site nao validado e sem curl.exe do sistema")
    cmd = [_CURL, "-sS", "-L", "-f", "--max-time", str(timeout)]
    for k, v in headers.items():
        cmd += ["-H", f"{k}: {v}"]
    if dest is not None:
        cmd += ["-o", str(dest)]
    cmd.append(url)
    p = subprocess.run(cmd, capture_output=True, timeout=timeout + 5,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode != 0:
        raise NetError(p.stderr.decode("utf-8", "replace").strip()[:200] or f"curl {p.returncode}")
    return p.stdout


def get(url: str, params: dict | None = None, headers: dict[str, str] | None = None,
        timeout: int = TIMEOUT) -> bytes:
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    h = {"User-Agent": USER_AGENT, **(headers or {})}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        raise NetError(f"HTTP {e.code} em {urllib.parse.urlsplit(url).netloc}") from e
    except (urllib.error.URLError, ssl.SSLError) as e:
        if _is_cert_error(e):
            return _curl(url, h, None, timeout)
        raise NetError(str(getattr(e, "reason", e))) from e


def get_json(url: str, params: dict | None = None, **kw: Any) -> Any:
    return json.loads(get(url, params, **kw).decode("utf-8"))


def download(url: str, dest: Path, timeout: int = 600) -> Path:
    """Baixa para dest (arquivo temporario ao lado, renomeado no fim)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    h = {"User-Agent": USER_AGENT}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            with open(tmp, "wb") as f:
                shutil.copyfileobj(r, f, 1 << 16)
            want = r.headers.get("Content-Length")
        # lido em blocos, o urllib nao reclama se o outro lado fechar antes da hora:
        # a musica cortada seguia para o preparo e virava pacote pela metade
        got = tmp.stat().st_size
        if want and want.isdigit() and got != int(want):
            tmp.unlink(missing_ok=True)
            raise NetError(f"download incompleto: chegaram {got} de {want} bytes")
    except urllib.error.HTTPError as e:
        raise NetError(f"HTTP {e.code} ao baixar") from e
    except (urllib.error.URLError, ssl.SSLError) as e:
        if not _is_cert_error(e):
            raise NetError(str(getattr(e, "reason", e))) from e
        _curl(url, h, tmp, timeout)
    tmp.replace(dest)
    return dest
