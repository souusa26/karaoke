"""Pagina dos convidados (FRONTEND.md 7.8), servida pelo proprio cliente.

HTTP simples na rede local, porque a pagina nao usa microfone. O token da
sessao vai na URL (?s=CODIGO); sem ele a API responde 403. Roda numa thread
com o proprio loop asyncio, fora da thread da interface e longe da de audio.
"""

from __future__ import annotations

import asyncio
import errno
import ipaddress
import math
import socket
import threading
import time
from pathlib import Path

# aiohttp so e importado ao subir o servidor: custa ~0,3 s e nao pode
# atrasar a abertura da janela (alvo de 2 s, FRONTEND.md 8).
web = None

from .library import Library, clean_name, sort_songs
from .server_client import ServerError
from .photos import PhotoStore
from .paths import CLIENT_DIR
from scoring import DIFFICULTY_LABEL  # shared/, depois de .paths

WEB_DIR = CLIENT_DIR / "web"
DEFAULT_PORT = 8080
FEEDBACK_MAX, FEEDBACK_EVERY_S = 5, 600     # mensagens por celular a cada 10 min: trava so a brincadeira
SAME_ORDER_S = 4.0           # o mesmo pedido outra vez neste prazo e toque duplo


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
        lyrics = bool(s.get("has_lyrics"))
        return {"state": "ready", "label": "pronta" if lyrics else "sem letra", "lyrics": lyrics}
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
        self.on_enqueue = None     # chamado (na thread do servidor) com o pedido novo
        self.on_withdraw = None    # idem, com (nome, musica) de quem desistiu
        self.can_duet = None       # posto pelo app: () -> ha segundo microfone na TV?
        # controle remoto (12/12/2026): o app poe aqui um objeto com unlock(pin, de
        # onde) -> (ok, msg), command(cmd, arg) -> dict e state() -> dict. So com PIN.
        self.remote = None
        self._remote_tokens: set[str] = set()   # celulares liberados (ate fechar o app)
        # endereco do celular -> mensagens recentes (id e hora), para o limite. So na
        # memoria: o endereco nunca vai com a mensagem, que pode ser sem nome
        self._feedback_at: dict[str, dict[str, float]] = {}
        self._orders: dict[tuple, dict] = {}    # pedidos de agora ha pouco, contra toque duplo
        self.error = ""
        self.running = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._runner: web.AppRunner | None = None

    # ---- rotas --------------------------------------------------------------

    def _check(self, req: web.Request, token: str | None) -> None:
        if not token or token.upper() != self.lib.session["token"]:
            # festa nova troca o codigo: a pagina aberta precisa dizer o que fazer
            raise web.HTTPForbidden(text="Esta festa acabou ou o código mudou. Escaneie de novo o QR code da TV")

    async def _lib(self, fn, *args, **kw):
        """Biblioteca fora do laco da pagina. No modo servidor a consulta vai pela
        internet; feita aqui dentro, uma lenta segurava todos os celulares (medido
        em 22/12/2026: cinco celulares, o ultimo esperou 15 s). Sem conexao, o
        convidado ve o motivo em vez de um erro 500."""
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, lambda: fn(*args, **kw))
        except ServerError:
            raise web.HTTPServiceUnavailable(
                text="A TV está sem internet agora. Tente de novo daqui a pouco") from None

    async def index(self, req: web.Request) -> web.StreamResponse:
        # comprimida (gzip) para quem aceita: ~4x menor no celular
        resp = web.Response(body=(WEB_DIR / "index.html").read_bytes(), content_type="text/html",
                            charset="utf-8", headers={"Cache-Control": "no-cache"})
        resp.enable_compression()
        return resp

    async def session(self, req: web.Request) -> web.Response:
        self._check(req, req.query.get("s"))
        # "duet": a pagina avisa, antes do pedido, que a TV esta com um microfone so
        duet = {} if self.can_duet is None else {"duet": bool(self.can_duet())}
        return web.json_response({"ok": True, "code": self.lib.session["token"], **duet})

    async def join(self, req: web.Request) -> web.Response:
        data = await req.json()
        self._check(req, data.get("s"))
        name = clean_name(data.get("name", ""))
        if not name:
            return web.json_response({"error": "diga seu nome"}, status=400)
        sugg = [n for n in await self._lib(self.lib.suggest_singers, name) if n != name]
        return web.json_response({"name": name, "suggestions": sugg})

    async def songs(self, req: web.Request) -> web.Response:
        self._check(req, req.query.get("s"))
        q = req.query.get("q", "")
        rows = sort_songs(await self._lib(self.lib.songs, q), req.query.get("order", ""))
        out = []
        for s in rows[:60]:                 # corta depois de ordenar: antes, as novas podiam ficar de fora
            st = _song_state(s, None)
            out.append({"id": s["id"], "title": s["title"], "artist": s["artist"] or "",
                        "duration": s["duration_s"], **st})
        return web.json_response(out)

    async def enqueue(self, req: web.Request) -> web.Response:
        """Pedido de musica. O mesmo pedido em seguida (toque duplo em Pedir) recebe a
        resposta do primeiro: antes entrava duas vezes na fila (23/12/2026)."""
        data = await req.json()
        self._check(req, data.get("s"))
        name, partner = clean_name(data.get("name", "")), clean_name(data.get("partner", ""))
        key, now = (name.lower(), str(data.get("song_id")), partner.lower()), time.monotonic()
        self._orders = {k: o for k, o in self._orders.items() if now - o["at"] < SAME_ORDER_S}
        o = self._orders.get(key)
        if o is None:
            o = self._orders[key] = {"at": math.inf}      # inf: ainda sem resposta
            o["task"] = asyncio.ensure_future(self._order(name, data.get("song_id", 0), partner))
        body, status = await asyncio.shield(o["task"])
        o["at"] = min(o["at"], time.monotonic())
        if status != 200:
            self._orders.pop(key, None)                   # recusado: tentar de novo vale
        return web.json_response(body, status=status)

    async def _order(self, name: str, song_id, partner: str) -> tuple[dict, int]:
        try:
            r = await self._lib(self.lib.enqueue, name, int(song_id), requested_by="convidado", partner=partner)
        except (ValueError, TypeError) as e:
            return {"error": str(e)}, 400
        except web.HTTPException as e:
            return {"error": e.text}, e.status
        if self.on_enqueue:
            try:
                self.on_enqueue(r)
            except Exception:          # aviso na TV nunca derruba o pedido
                pass
        return r, 200

    async def withdraw(self, req: web.Request) -> web.Response:
        """A pessoa desiste de um pedido dela (ou da dupla dela): {s, name, id}.
        So o que ainda espera: quem ja esta no microfone sai pela TV."""
        data = await req.json()
        self._check(req, data.get("s"))
        name = clean_name(data.get("name", ""))
        mine = await self._lib(self.lib.my_queue, name)
        q = next((q for q in mine if q["id"] == data.get("id") and q["state"] in ("waiting", "ready")), None)
        if q is None:
            return web.json_response({"error": "esse pedido não está mais na espera"}, status=400)
        await self._lib(self.lib.remove, q["id"])
        self._orders.clear()           # desistiu e pediu de novo: vale
        if self.on_withdraw:
            try:
                self.on_withdraw(name, q["title"])
            except Exception:          # aviso na TV nunca derruba o pedido
                pass
        return web.json_response({"ok": True})

    # ---- controle remoto (so com PIN) ---------------------------------------

    def _check_remote(self, req: web.Request, data: dict) -> None:
        self._check(req, data.get("s"))
        if self.remote is None:
            raise web.HTTPServiceUnavailable(text="controle indisponível")
        if data.get("t") not in self._remote_tokens:
            raise web.HTTPUnauthorized(text="digite o PIN para usar o controle")

    async def remote_unlock(self, req: web.Request) -> web.Response:
        data = await req.json()
        self._check(req, data.get("s"))
        if self.remote is None:
            return web.json_response({"error": "controle indisponível"}, status=503)
        pin = str(data.get("pin", ""))[:12]
        loop = asyncio.get_running_loop()
        ok, msg = await loop.run_in_executor(None, self.remote.unlock, pin, req.remote or "?")   # PBKDF2 leva ~0,2 s
        if not ok:
            return web.json_response({"error": msg}, status=403)
        import secrets
        t = secrets.token_urlsafe(18)
        self._remote_tokens.add(t)
        return web.json_response({"t": t})

    async def remote_cmd(self, req: web.Request) -> web.Response:
        data = await req.json()
        self._check_remote(req, data)
        cmd = str(data.get("cmd", ""))[:20]
        arg = data.get("arg") if isinstance(data.get("arg"), dict) else {}
        # {"ask": ...}: o comando cortaria quem esta cantando, e quem pediu confirma antes
        r = self.remote.command(cmd, arg) or {}
        return web.json_response(r, status=400) if r.get("error") else web.json_response({"ok": True, **r})

    async def remote_state(self, req: web.Request) -> web.Response:
        self._check_remote(req, {"s": req.query.get("s"), "t": req.query.get("t")})
        return web.json_response(self.remote.state())

    async def ranking_reset(self, req: web.Request) -> web.Response:
        """Zera o ranking pelo celular: {s, pin}. O PIN e pedido toda vez."""
        data = await req.json()
        self._check(req, data.get("s"))
        if self.remote is None:
            return web.json_response({"error": "indisponível"}, status=503)
        pin = str(data.get("pin", ""))[:12]
        loop = asyncio.get_running_loop()
        ok, msg = await loop.run_in_executor(None, self.remote.reset_ranking, pin, req.remote or "?")
        if not ok:
            return web.json_response({"error": msg}, status=403)
        return web.json_response({"ok": True, "msg": msg})

    # ---- feedback: qualquer pessoa escreve, so quem tem o PIN le ------------

    async def feedback(self, req: web.Request) -> web.Response:
        """Comentario ou aviso de erro: {s, id, kind, text, name}. Nome vazio vale."""
        data = await req.json()
        self._check(req, data.get("s"))
        who, now = req.remote or "", time.time()
        uid = str(data.get("id") or now)[:40]
        sent = {k: t for k, t in self._feedback_at.get(who, {}).items() if now - t < FEEDBACK_EVERY_S}
        if len(sent) >= FEEDBACK_MAX and uid not in sent:       # reenviar a mesma depois de uma falha pode
            return web.json_response({"error": f"Já chegaram {FEEDBACK_MAX} mensagens deste celular. "
                                               "Espere alguns minutos para mandar outra"}, status=429)
        try:
            await self._lib(self.lib.save_feedback, {"kind": data.get("kind"), "text": data.get("text"),
                                                     "name": data.get("name"), "uid": uid})
        except ValueError as e:
            return web.json_response({"error": str(e)}, status=400)
        self._feedback_at[who] = {**sent, uid: now}
        return web.json_response({"ok": True})

    async def feedback_list(self, req: web.Request) -> web.Response:
        """A lista: {s, pin}. O PIN e pedido toda vez, como em zerar o ranking."""
        data = await req.json()
        self._check(req, data.get("s"))
        if self.remote is None:
            return web.json_response({"error": "indisponível"}, status=503)
        pin = str(data.get("pin", ""))[:12]
        loop = asyncio.get_running_loop()
        ok, msg, rows = await loop.run_in_executor(None, self.remote.feedbacks, pin, req.remote or "?")
        if not ok:
            return web.json_response({"error": msg}, status=403)
        return web.json_response({"rows": [
            {"kind": r["kind"], "name": r["name"], "text": r["text"], "at": r["created_at"],
             "thisParty": bool(r["this_party"])} for r in rows]}, headers={"Cache-Control": "no-store"})

    async def ranking(self, req: web.Request) -> web.Response:
        """Ranking para o celular: esta festa (padrao) ou sempre (?all=1). Com
        notas em mais de um nivel, abre no nivel em uso na TV (?level=todos
        junta tudo), para o celular e a TV mostrarem a mesma ordem."""
        self._check(req, req.query.get("s"))
        session_only = req.query.get("all") != "1"
        levels = await self._lib(self.lib.levels_sung, session_only)
        asked = req.query.get("level") or (self.remote.level() if self.remote else "")
        level = asked if len(levels) > 1 and asked in levels else None
        rows = await self._lib(self.lib.ranking, session_only=session_only, limit=30, difficulty=level)
        return web.json_response({
            "levels": [{"key": k, "label": DIFFICULTY_LABEL[k]} for k in levels] if len(levels) > 1 else [],
            "level": level or "todos",
            "rows": [
                {"pos": i + 1, "name": r["name"], "best": round(float(r["best"] or 0), 1),
                 "runs": r["runs"], "song": r["song"] or "", "color": r["color"] or "#FF2D95",
                 "speaker": bool(r.get("heard_speaker")),
                 "photo": self.photos.path(r["name"]) is not None}
                for i, r in enumerate(rows)]})

    async def photo(self, req: web.Request) -> web.Response:
        """Foto opcional da pessoa: {s, name, data: base64 JPEG}; data vazio remove."""
        import base64
        data = await req.json()
        self._check(req, data.get("s"))
        name = clean_name(data.get("name", ""))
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
        items = await self._lib(self.lib.my_queue, name)
        # quem a TV vai chamar agora: o celular da pessoa avisa que esta na hora
        first = await self._lib(self.lib.next_item) if items else None
        out = [{"id": q["id"], "title": q["title"], "artist": q["artist"] or "",
                "state": q["state"], "label": labels.get(q["state"], q["state"]),
                "ahead": q["ahead"], "next": bool(first and first["id"] == q["id"]),
                "singer": q.get("singer") or "", "partner": q.get("partner") or ""} for q in items]
        return web.json_response(out)

    async def party(self, req: web.Request) -> web.Response:
        """A fila da festa inteira (a mesma da TV): cantando agora, proximos e
        quem ja cantou. A foto nao vai aqui: so se a pessoa tem uma; o celular
        busca em /api/photo."""
        self._check(req, req.query.get("s"))
        p = await self._lib(self.lib.party_queue)

        def item(q: dict) -> dict:
            return {"id": q["id"], "title": q["title"], "artist": q["artist"] or "",
                    "singer": q.get("singer") or "", "partner": q.get("partner") or "",
                    "ahead": q.get("ahead", 0), "playable": bool(q.get("playable")),
                    "color": q.get("color") or "#FF2D95", "partnerColor": q.get("partner_color") or "#00E5FF",
                    "photo": bool(q.get("singer")) and self.photos.path(q["singer"]) is not None,
                    "partnerPhoto": bool(q.get("partner")) and self.photos.path(q["partner"]) is not None}
        return web.json_response({"now": item(p["now"]) if p["now"] else None,
                                  "next": [item(q) for q in p["next"]],
                                  "done": [item(q) for q in p["done"][:30]]})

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
                web.post("/api/withdraw", self.withdraw),
                web.get("/api/mine", self.mine),
                web.get("/api/party", self.party),
                web.post("/api/photo", self.photo),
                web.get("/api/ranking", self.ranking),
                web.get("/api/photo", self.photo_get),
                web.get("/api/find", self.find),
                web.post("/api/fetch", self.fetch),
                web.get("/api/fetches", self.fetches),
                web.post("/api/remote/unlock", self.remote_unlock),
                web.post("/api/remote", self.remote_cmd),
                web.get("/api/remote/state", self.remote_state),
                web.post("/api/ranking/reset", self.ranking_reset),
                web.post("/api/feedback", self.feedback),
                web.post("/api/feedback/list", self.feedback_list),
            ])
            self._runner = web.AppRunner(app, access_log=None)
            try:
                loop.run_until_complete(self._runner.setup())
                site = web.TCPSite(self._runner, "0.0.0.0", self.port)
                loop.run_until_complete(site.start())
                self.running, self.error = True, ""
            except OSError as e:
                self.error = (f"a porta {self.port} já está em uso. O karaokê pode estar aberto duas vezes: feche um deles"
                              if e.errno == errno.EADDRINUSE else
                              f"o Windows não liberou a porta {self.port} (erro {e.errno})")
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
