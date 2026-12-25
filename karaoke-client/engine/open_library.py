"""Busca e download pelos convidados, na pagina do QR code (11/12/2026).

Desde 11/12/2026, a pedido do usuario, a busca do celular usa so o YouTube
(API local em Go, providers/youtube.py), a mesma fonte do anfitriao. Antes
usava so bibliotecas abertas (Internet Archive e Jamendo); os provedores
continuam no projeto. O usuario foi avisado de que convidados baixam sem
aprovacao e de que cada busca gasta ~115 unidades da cota diaria de 10.000.

Sem aprovacao do anfitriao (pedido do usuario). Para a festa nao virar um
download sem fim, ha limites:
- no maximo MAX_ACTIVE downloads ao mesmo tempo;
- no maximo PER_GUEST pedidos por pessoa a cada vez que o app abre;
- faixas com mais de MAX_MINUTES nao aparecem (as sem duracao aparecem).
O anfitriao pode desligar tudo em Configuracoes > Musicas.
"""

from __future__ import annotations

import importlib
import threading
from typing import Callable

from . import plain
from .downloader import Downloader
from .remote import Registry

OPEN_SOURCES = ["youtube"]
MAX_ACTIVE = 2
PER_GUEST = 3
MAX_MINUTES = 12


def open_registry(jamendo_client_id: str = "", youtube_api_url: str = "") -> Registry:
    reg = Registry()
    cfg = {"jamendo": {"client_id": jamendo_client_id}, "youtube": {"api_url": youtube_api_url}}
    for name in OPEN_SOURCES:
        try:
            mod = importlib.import_module(f"providers.{name}")
        except ImportError:
            continue
        reg._install(mod, cfg, name)
    return reg


class OpenDownloader(Downloader):
    """O Downloader de sempre, com o registro trocado pelo das fontes do celular."""

    def __init__(self, jamendo_client_id: str = "", youtube_api_url: str = "") -> None:
        super().__init__(jamendo_client_id, youtube_api_url)
        self.reg = open_registry(self._jamendo, self._youtube)

    def set_jamendo(self, client_id: str) -> None:
        self._jamendo = client_id or ""
        self.reg = open_registry(self._jamendo, self._youtube)

    def set_youtube(self, api_url: str) -> None:
        self._youtube = api_url or ""
        self.reg = open_registry(self._jamendo, self._youtube)

    def search(self, query: str, limit: int = 12):
        res, errs = super().search(query, limit)
        res = [r for r in res if r["allowed"] and not (r["duration"] and r["duration"] > MAX_MINUTES * 60)]
        return res, errs


class GuestFetcher:
    """Fila de downloads pedidos pelo celular.

    deliver(path) recebe o arquivo baixado: em modo local manda preparar; em
    modo servidor envia ao servidor (que prepara la)."""

    def __init__(self, dl: OpenDownloader, deliver: Callable, on_change: Callable | None = None,
                 is_ready: Callable[[str], bool] | None = None) -> None:
        self.dl = dl
        self.deliver = deliver
        self.is_ready = is_ready or (lambda name: False)   # nome do arquivo -> ja esta na lista?
        self.on_change = on_change or (lambda: None)
        self.enabled = True
        self._jobs: dict[str, dict] = {}       # chave -> {state, label, title, who}
        self._per: dict[str, int] = {}
        self._lock = threading.Lock()

    def search(self, q: str) -> tuple[list[dict], list[str]]:
        if not self.enabled:
            return [], ["O anfitrião desligou a busca pelo celular. Escolha uma música da lista."]
        res, errs = self.dl.search(q)
        with self._lock:
            for r in res:
                j = self._jobs.get(r["key"])
                r["state"] = j["state"] if j else ""
                r["label"] = j["label"] if j else ""
        return res, plain.search(errs)

    def sources(self) -> list[str]:
        return self.dl.sources()

    def request(self, key: str, who: str) -> dict:
        who = " ".join(str(who).split())[:40]
        if not self.enabled:
            return {"error": "o anfitrião desligou os downloads pelo celular"}
        if not who:
            return {"error": "diga seu nome antes"}
        c = self.dl.candidate(key)
        if c is None:
            return {"error": "resultado expirou; busque de novo"}
        with self._lock:
            j = self._jobs.get(key)
            if j and j["state"] != "error":
                return dict(j)                 # alguem ja pediu: nao baixa duas vezes
            if sum(1 for x in self._jobs.values() if x["state"] == "downloading") >= MAX_ACTIVE:
                return {"error": f"já tem {MAX_ACTIVE} músicas baixando; tente daqui a pouco"}
            k = who.lower()
            if self._per.get(k, 0) >= PER_GUEST:
                return {"error": f"limite de {PER_GUEST} músicas por pessoa nesta festa"}
            self._per[k] = self._per.get(k, 0) + 1
            job = {"key": key, "state": "downloading", "label": "baixando",
                   "title": c.title or "", "artist": c.artist or "", "who": who}
            self._jobs[key] = job
        threading.Thread(target=self._work, args=(key,), daemon=True, name="download-convidado").start()
        self.on_change()
        return dict(job)

    def _set(self, key: str, state: str, label: str) -> None:
        with self._lock:
            self._jobs[key].update(state=state, label=label)
        self.on_change()

    def _work(self, key: str) -> None:
        try:
            path, _a, _t = self.dl.download(key)
        except Exception as e:  # rede, licenca, disco
            self._set(key, "error", f"falhou: {plain.download(str(e))}")
            with self._lock:                       # erro nao gasta a cota da pessoa
                k = self._jobs[key]["who"].lower()
                self._per[k] = max(0, self._per.get(k, 0) - 1)
            return
        try:
            self.deliver(path)
        except Exception as e:
            self._set(key, "error", f"baixou, mas não consegui preparar; avise quem organiza ({type(e).__name__})")
            return
        with self._lock:
            self._jobs[key]["file"] = path.stem
        self._set(key, "preparing", "preparando (alguns minutos); aparece em Músicas quando ficar pronta")

    def jobs(self, who: str = "") -> list[dict]:
        k = " ".join(str(who).split()).lower()
        with self._lock:
            mine = [j for j in self._jobs.values() if not k or j["who"].lower() == k]
        for j in mine:
            if j["state"] == "preparing" and j.get("file"):
                try:
                    done = self.is_ready(j["file"])
                except Exception:
                    done = False
                if done:
                    with self._lock:
                        j.update(state="ready", label="pronta: peça em Músicas")
        with self._lock:
            return [dict(j) for j in mine]


__all__ = ["OpenDownloader", "GuestFetcher", "open_registry", "OPEN_SOURCES"]
