"""Pagina dos convidados (FRONTEND.md 7.8), servida pelo proprio cliente.

HTTP simples na rede local, porque a pagina nao usa microfone. O token da
sessao vai na URL (?s=CODIGO); sem ele a API responde 403. Roda numa thread
com o proprio loop asyncio, fora da thread da interface e longe da de audio.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import threading
from pathlib import Path

# aiohttp so e importado ao subir o servidor: custa ~0,3 s e nao pode
# atrasar a abertura da janela (alvo de 2 s, FRONTEND.md 8).
web = None

from .library import Library
from .photos import PhotoStore
from .paths import CLIENT_DIR

WEB_DIR = CLIENT_DIR / "web"
DEFAULT_PORT = 8080


def local_addresses() -> dict[str, str]:
    """IP da rede local e, se houver, o do Tailscale (100.64.0.0/10)."""
    out: dict[str, str] = {}
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))     # UDP: so escolhe a rota, nao envia nada
        out["lan"] = s.getsockname()[0]
        s.close()
    except OSError:
        pass
    ts_net = ipaddress.ip_network("100.64.0.0/10")
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ipaddress.ip_address(ip) in ts_net:
                out["tailscale"] = ip
            elif "lan" not in out and not ip.startswith("127."):
                out["lan"] = ip
    except OSError:
        pass
    return out


def _song_state(s: dict, prep: dict | None) -> dict:
    if s.get("playable"):
        return {"state": "ready", "label": "pronta" if s.get("has_lyrics") else "cantável, sem letra"}
    if prep and prep.get("state") in ("pending", "running"):
        return {"state": "working", "label": f"processando {int(prep['fraction'] * 100)}%"}
    if prep and prep.get("state") == "failed":
        return {"state": "error", "label": "falhou"}
    return {"state": "idle", "label": "não preparada"}


class GuestServer:
    def __init__(self, library: Library, port: int = DEFAULT_PORT,
                 photos: PhotoStore | None = None) -> None:
        self.lib = library
        self.photos = photos or PhotoStore()
        self.port = port
        self.fetcher = None        # GuestFetcher (engine/open_library.py), posto pelo app
        self.error = ""
        self.running = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._runner: web.AppRunner | None = None

    # ---- rotas --------------------------------------------------------------

    def _check(self, req: web.Request, token: str | None) -> None:
        if not token or token.upper() != self.lib.session["token"]:
            raise web.HTTPForbidden(text="código da festa inválido ou vencido")

    async def index(self, req: web.Request) -> web.StreamResponse:
        return web.FileResponse(WEB_DIR / "index.html",
                                headers={"Cache-Control": "no-cache"})

    async def session(self, req: web.Request) -> web.Response:
        self._check(req, req.query.get("s"))
        return web.json_response({"ok": True, "code": self.lib.session["token"]})

    async def join(self, req: web.Request) -> web.Response:
        data = await req.json()
        self._check(req, data.get("s"))
        name = " ".join(str(data.get("name", "")).split())[:40]
        if not name:
            return web.json_response({"error": "diga seu nome"}, status=400)
        sugg = [n for n in self.lib.suggest_singers(name) if n != name]
        return web.json_response({"name": name, "suggestions": sugg})

    async def songs(self, req: web.Request) -> web.Response:
        self._check(req, req.query.get("s"))
        q = req.query.get("q", "")
        out = []
        for s in self.lib.songs(q)[:60]:
            st = _song_state(s, None)
            out.append({"id": s["id"], "title": s["title"], "artist": s["artist"] or "",
                        "duration": s["duration_s"], **st})
        return web.json_response(out)

    async def enqueue(self, req: web.Request) -> web.Response:
        data = await req.json()
        self._check(req, data.get("s"))
        try:
            r = self.lib.enqueue(str(data.get("name", "")), int(data.get("song_id", 0)),
                                 requested_by="convidado",
                                 partner=" ".join(str(data.get("partner", "")).split())[:40])
        except (ValueError, TypeError) as e:
            return web.json_response({"error": str(e)}, status=400)
        return web.json_response(r)

    async def ranking(self, req: web.Request) -> web.Response:
        """Ranking para o celular: esta festa (padrao) ou sempre (?all=1)."""
        self._check(req, req.query.get("s"))
        session_only = req.query.get("all") != "1"
        rows = self.lib.ranking(session_only=session_only, limit=30)
        return web.json_response([
            {"pos": i + 1, "name": r["name"], "best": round(float(r["best"] or 0), 1),
             "runs": r["runs"], "song": r["song"] or "", "color": r["color"] or "#FF2D95",
             "photo": self.photos.path(r["name"]) is not None}
            for i, r in enumerate(rows)])

    async def photo(self, req: web.Request) -> web.Response:
        """Foto opcional da pessoa: {s, name, data: base64 JPEG}; data vazio remove."""
        import base64
        data = await req.json()
        self._check(req, data.get("s"))
        name = " ".join(str(data.get("name", "")).split())[:40]
        raw = str(data.get("data", ""))
        try:
            if not raw:
                self.photos.delete(name)
                return web.json_response({"ok": True, "removed": True})
            if raw.startswith("data:"):
                raw = raw.split(",", 1)[1]
            self.photos.save(name, base64.b64decode(raw, validate=True))
        except (ValueError, TypeError) as e:
            return web.json_response({"error": str(e) or "foto inválida"}, status=400)
        return web.json_response({"ok": True})

    async def photo_get(self, req: web.Request) -> web.StreamResponse:
        self._check(req, req.query.get("s"))
        p = self.photos.path(req.query.get("name", ""))
        if not p:
            raise web.HTTPNotFound()
        return web.FileResponse(p, headers={"Cache-Control": "no-store"})

    async def mine(self, req: web.Request) -> web.Response:
        self._check(req, req.query.get("s"))
        name = req.query.get("name", "")
        labels = {"waiting": "na fila", "ready": "na fila", "singing": "cantando agora",
                  "done": "já cantou", "skipped": "removida"}
        out = [{"id": q["id"], "title": q["title"], "artist": q["artist"] or "",
                "state": q["state"], "label": labels.get(q["state"], q["state"]),
                "ahead": q["ahead"], "singer": q.get("singer") or "",
                "partner": q.get("partner") or ""} for q in self.lib.my_queue(name)]
        return web.json_response(out)

    # ---- busca em bibliotecas abertas (engine/open_library.py) -------------

    async def find(self, req: web.Request) -> web.Response:
        self._check(req, req.query.get("s"))
        if self.fetcher is None:
            return web.json_response({"results": [], "errors": ["busca indisponível"], "sources": []})
        q = " ".join(req.query.get("q", "").split())[:100]
        if len(q) < 2:
            return web.json_response({"results": [], "errors": [], "sources": self.fetcher.sources()})
        loop = asyncio.get_running_loop()
        res, errs = await loop.run_in_executor(None, self.fetcher.search, q)
        return web.json_response({"results": res[:20], "errors": errs, "sources": self.fetcher.sources(),
                                  "enabled": self.fetcher.enabled})

    async def fetch(self, req: web.Request) -> web.Response:
        data = await req.json()
        self._check(req, data.get("s"))
        if self.fetcher is None:
            return web.json_response({"error": "busca indisponível"}, status=400)
        r = self.fetcher.request(str(data.get("key", "")), str(data.get("name", "")))
        return web.json_response(r, status=400 if "error" in r else 200)

    async def fetches(self, req: web.Request) -> web.Response:
        self._check(req, req.query.get("s"))
        return web.json_response(self.fetcher.jobs(req.query.get("name", "")) if self.fetcher else [])

    # ---- ciclo de vida ------------------------------------------------------

    def start(self) -> None:
        if self.running:
            return
        global web
        from aiohttp import web as _web
        web = _web
        ready = threading.Event()

        def run() -> None:
            loop = asyncio.new_event_loop()
            self._loop = loop
            asyncio.set_event_loop(loop)
            app = web.Application()
            app.add_routes([
                web.get("/", self.index),
                web.get("/api/session", self.session),
                web.post("/api/join", self.join),
                web.get("/api/songs", self.songs),
                web.post("/api/queue", self.enqueue),
                web.get("/api/mine", self.mine),
                web.post("/api/photo", self.photo),
                web.get("/api/ranking", self.ranking),
                web.get("/api/photo", self.photo_get),
                web.get("/api/find", self.find),
                web.post("/api/fetch", self.fetch),
                web.get("/api/fetches", self.fetches),
            ])
            self._runner = web.AppRunner(app, access_log=None)
            try:
                loop.run_until_complete(self._runner.setup())
                site = web.TCPSite(self._runner, "0.0.0.0", self.port)
                loop.run_until_complete(site.start())
                self.running, self.error = True, ""
            except OSError as e:
                self.error = f"porta {self.port} ocupada ou bloqueada: {e.strerror or e}"
                ready.set()
                return
            ready.set()
            loop.run_forever()
            loop.run_until_complete(self._runner.cleanup())
            loop.close()

        threading.Thread(target=run, daemon=True, name="guest-http").start()
        ready.wait(5)

    def stop(self) -> None:
        if self._loop and self.running:
            self._loop.call_soon_threadsafe(self._loop.stop)
        self.running = False
