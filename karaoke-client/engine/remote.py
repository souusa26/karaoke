"""Acesso as fontes remotas do servidor (karaoke-server/providers).

Os providers sao codigo do servidor, so biblioteca padrao. Em modo local o
cliente usa o mesmo codigo; quando a API existir, a busca passa por ela.
"""

from __future__ import annotations

import sys

from .paths import CLIENT_DIR

SERVER_DIR = CLIENT_DIR.parent / "karaoke-server"
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from providers import net  # noqa: E402
from providers.base import Candidate, NotPermitted, ProviderError  # noqa: E402,F401
from providers.registry import Registry  # noqa: E402

__all__ = ["net", "Candidate", "NotPermitted", "ProviderError", "registry"]


def registry(jamendo_client_id: str = "", youtube_api_url: str = "") -> Registry:
    reg = Registry()
    reg.load_builtin({"jamendo": {"client_id": jamendo_client_id},
                      "youtube": {"api_url": youtube_api_url}})
    return reg
