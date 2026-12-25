"""
api.py - Servidor do karaoke para clientes em outras maquinas (Tailscale).

Roda no desktop (o da GPU). O notebook, com o cliente, fala com ele pela rede
do Tailscale como se estivesse em casa: biblioteca, fila, ranking, preparo,
busca e download de musicas ficam aqui; o cliente baixa os arquivos de cada
musica para um cache local na hora de cantar (o audio toca no notebook, nada
de audio ao vivo pela rede: PROJETO.md 3).

Implementacao de 10/12/2026: em vez de reescrever biblioteca, preparo e
download, este processo usa os mesmos modulos que o cliente usava em "modo
local" (karaoke-client/engine). O banco e o mesmo data/karaoke.db.

Seguranca: escuta so em 127.0.0.1 e no IP do Tailscale (100.x), nunca na
rede local nem na internet. Quem entra no Tailscale ja foi autorizado pelo
dono da conta. Sem chave adicional.

Uso (normalmente sem janela, ver iniciar-servidor.ps1):
    E:\\karaoke\\.venv-client\\Scripts\\pythonw.exe E:\\karaoke\\karaoke-server\\api.py
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CLIENT = ROOT / "karaoke-client"
sys.path.insert(0, str(CLIENT))

from aiohttp import web  # noqa: E402

from engine import covers  # noqa: E402
from engine import preparer as prepmod  # noqa: E402
from engine.downloader import Downloader  # noqa: E402
from engine.guest_server import local_addresses  # noqa: E402
from engine.library import Library  # noqa: E402

DEFAULT_PORT = 8765
API_VERSION = 1
LOG = HERE / "logs" / "api.log"
TRANSFER = HERE / "data" / "transfer"      # audio ja comprimido para mandar, um por musica
# Vorbis de qualidade 0,7: 8,8 MB contra 31,6 MB em FLAC numa musica de 160 s
# (medido em 22/12/2026), com o mesmo tamanho em amostras e sem deslocamento
OGG_LEVEL = 0.3                            # escala do soundfile: 0 = melhor, 1 = menor
WRITE_BLOCK = 1 << 16                      # quadros por escrita: o codificador nao gosta de tudo de uma vez
# arquivos de um pacote que o cliente precisa (o resto fica no servidor)
PACKAGE_FILES = ["instrumental.wav", "vocals.wav", "reference.npz", "notes.json",
                 "meta.json", "lyrics.json", "playback_pitch.npy", "banner.jpg",
                 "loudness.json"]   # volume nivelado: medido uma vez, aqui

RPC = {"songs", "song", "singers", "suggest_singers", "save_performance", "best_before",
       "ranking", "rank_of", "levels_sung", "songs_with_runs", "new_session", "queue", "enqueue",
       "set_queue_state", "remove", "move", "next_item", "my_queue",
       "start_singing", "requeue", "clear_history", "party_queue", "singer_id", "scan",
       "rename_song", "save_feedback", "feedbacks"}      # o PIN da lista e conferido no app

log = logging.getLogger("karaoke.api")


def _jsonable(x):
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, Path):
        return str(x)
    if hasattr(x, "keys") and hasattr(x, "__getitem__"):       # sqlite3.Row
        return {k: _jsonable(x[k]) for k in x.keys()}
    if hasattr(x, "item"):                                      # numpy escalar
        return x.item()
    return x


class Server:
    def __init__(self, jamendo: str = "", db: Path | None = None, youtube: str = "") -> None:
        self.lib = Library(db) if db else Library()
        self.version = 0
        self.lib.listeners.append(self._bump)
        self.prep = prepmod.Preparer(on_change=self._on_prep)
        self.dl = Downloader(jamendo, youtube)
        self._fetches: dict[str, dict] = {}        # chave da busca -> estado
        self._banner_lock = threading.Lock()
        self._transfer_lock = threading.Lock()
        self.started = time.time()

    def _bump(self) -> None:
        self.version += 1

    def _on_prep(self) -> None:
        self._bump()
        done = [j for j in self.prep.jobs.values() if j["state"] == "done" and not j.get("registered")]
        if done:
            for j in done:
                j["registered"] = True
            threading.Thread(target=self._after_prepare, daemon=True).start()

    def _after_prepare(self) -> None:
        self.lib.scan()
        self.banner_pass()

    # ---- capas --------------------------------------------------------------

    def banner_pass(self, force: bool = False) -> None:
        if not self._banner_lock.acquire(blocking=False):
            return
        try:
            for s in self.lib.songs():
                d = Path(s["dir"])
                if not covers.needs_banner(d, 0 if force else 24 * 3600):
                    continue
                try:
                    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    meta = {}
                artist = meta.get("artist") or s.get("artist") or ""
                title = meta.get("title") or s.get("title") or ""
                if not artist and " - " in title:
                    artist, title = (x.strip() for x in title.split(" - ", 1))
                try:
                    if covers.fetch_banner(d, artist, title):
                        with self.lib.lock:
                            self.lib.db.mark_song(s["id"], has_banner=1)
                        self._bump()
                except Exception as e:  # rede: segue
                    log.warning("capa de %s: %s", title, e)
        finally:
            self._banner_lock.release()

    # ---- arquivos de uma musica ----------------------------------------------

    def _pkg_dir(self, song_id: int) -> Path:
        s = self.lib.song(song_id)
        if not s or not s["dir"] or not s["playable"]:
            raise web.HTTPNotFound(text="música não encontrada")
        return Path(s["dir"])

    def files(self, song_id: int) -> list[dict]:
        d = self._pkg_dir(song_id)
        out = []
        for name in PACKAGE_FILES:
            f = d / name
            if f.exists():
                st = f.stat()
                out.append({"name": name, "size": st.st_size, "mtime": int(st.st_mtime),
                            "flac": name.endswith(".wav")})
        return out

    def transfer_path(self, song_id: int, name: str, fmt: str = "") -> Path:
        """WAV vai comprimido (fmt "ogg", ou "flac" para um notebook com versao
        antiga), convertido uma vez e guardado em data/transfer."""
        if name not in PACKAGE_FILES:
            raise web.HTTPNotFound()
        f = self._pkg_dir(song_id) / name
        if not f.exists():
            raise web.HTTPNotFound()
        if fmt not in ("ogg", "flac") or not name.endswith(".wav"):
            return f
        stem, st = Path(name).stem, f.stat()
        out = TRANSFER / str(song_id) / f"{stem}-{int(st.st_mtime)}.{fmt}"
        with self._transfer_lock:          # dois pedidos juntos escreviam no mesmo arquivo
            if not out.exists():
                import soundfile as sf
                out.parent.mkdir(parents=True, exist_ok=True)
                data, sr = sf.read(str(f), dtype="float32", always_2d=True)
                tmp = out.with_name(out.name + ".part")
                kw = (dict(format="OGG", subtype="VORBIS", compression_level=OGG_LEVEL) if fmt == "ogg"
                      else dict(format="FLAC", subtype="PCM_24"))
                with sf.SoundFile(str(tmp), "w", samplerate=sr, channels=data.shape[1], **kw) as o:
                    for i in range(0, len(data), WRITE_BLOCK):
                        o.write(data[i:i + WRITE_BLOCK])
                tmp.replace(out)
                for old in out.parent.glob(f"{stem}-*"):     # versao velha do mesmo audio
                    if old != out:
                        try:
                            old.unlink()
                        except OSError:
                            pass                             # ainda sendo enviada: fica
        return out


@web.middleware
async def only_the_app(req, handler):
    """Recusa pedido de alteracao vindo de uma pagina aberta no navegador.

    O app usa urllib, que nunca manda Origin nem Sec-Fetch-Site; navegador sempre
    manda em POST. Sem isto, qualquer site aberto numa maquina do Tailscale
    conseguia mandar uma musica para a lixeira ou zerar o ranking (medido em
    22/12/2026). Nao e senha: quem esta no Tailscale continua confiavel."""
    if req.method not in ("GET", "HEAD") and (
            "Origin" in req.headers or req.headers.get("Sec-Fetch-Site", "none") != "none"):
        raise web.HTTPForbidden(text="pedido vindo de um site recusado")
    return await handler(req)


def build_app(srv: Server) -> web.Application:
    routes = web.RouteTableDef()

    def ok(data) -> web.Response:
        return web.json_response(_jsonable(data), dumps=lambda o: json.dumps(o, ensure_ascii=False))

    @routes.get("/api/health")
    async def health(req):
        return ok({"name": "karaoke", "api": API_VERSION, "ogg": True, "songs": len(srv.lib.songs()),
                   "prepare": prepmod.available(), "uptime_s": int(time.time() - srv.started)})

    @routes.get("/api/state")
    async def state(req):
        return ok({"version": srv.version, "session": srv.lib.session, "jobs": srv.prep.jobs,
                   "fetches": srv._fetches, "sources": srv.dl.sources()})

    @routes.post("/api/rpc")
    async def rpc(req):
        body = await req.json()
        name, args = body.get("method"), body.get("args", [])
        kwargs = body.get("kwargs") or {}
        if name not in RPC:
            raise web.HTTPForbidden(text=f"método {name} não permitido")
        loop = asyncio.get_running_loop()
        try:
            res = await loop.run_in_executor(None, lambda: getattr(srv.lib, name)(*args, **kwargs))
        except (ValueError, TypeError) as e:
            return ok({"error": str(e), "type": "ValueError"})
        return ok({"result": res})

    @routes.post("/api/ranking/reset")
    async def ranking_reset(req):
        # o PIN e conferido no app antes de chamar (mesmo caminho do /api/trash)
        return ok({"result": srv.lib.reset_ranking()})

    @routes.post("/api/trash")
    async def trash(req):
        body = await req.json()
        try:
            dest = srv.lib.trash_song(int(body["song_id"]), prepmod.INBOX)
        except (OSError, ValueError) as e:
            return ok({"error": str(e)})
        return ok({"result": str(dest)})

    @routes.get("/api/songs/{sid}/files")
    async def files(req):
        return ok(srv.files(int(req.match_info["sid"])))

    @routes.get("/api/songs/{sid}/file/{name}")
    async def file(req):
        sid, name = int(req.match_info["sid"]), req.match_info["name"]
        fmt = req.query.get("fmt", "") or ("flac" if req.query.get("flac") == "1" else "")
        loop = asyncio.get_running_loop()
        path = await loop.run_in_executor(None, srv.transfer_path, sid, name, fmt)
        return web.FileResponse(path, headers={"Cache-Control": "max-age=60"})

    # ---- preparo, upload, busca e download -----------------------------------

    @routes.get("/api/pending")
    async def pending(req):
        known = set()
        for s in srv.lib.songs():
            try:
                m = json.loads((Path(s["dir"]) / "meta.json").read_text(encoding="utf-8"))
                if m.get("source"):
                    known.add(Path(m["source"]).name)
            except (OSError, ValueError, TypeError):
                pass
        return ok([{"source": str(p), "name": p.stem} for p in srv.prep.pending_sources(known)])

    @routes.post("/api/prepare")
    async def prepare(req):
        body = await req.json()
        src = Path(body["source"]).resolve()
        if src.parent != prepmod.INBOX.resolve() or not src.exists():
            raise web.HTTPForbidden(text="só arquivos da pasta musicas/ do servidor")
        srv.prep.submit(src)
        return ok({"result": str(src)})

    @routes.post("/api/lyrics")
    async def lyrics(req):
        """Refaz a letra: {song_id, text} (text null = de novo pelo LRCLIB)."""
        body = await req.json()
        s = srv.lib.song(int(body["song_id"]))
        if not s or not s["dir"]:
            raise web.HTTPNotFound(text="música não encontrada")
        text = body.get("text")
        lid = body.get("lrclib_id")
        srv.prep.redo_lyrics(Path(s["dir"]), f"letra:{s['id']}", text if isinstance(text, str) else None,
                             int(lid) if isinstance(lid, int) and lid > 0 else None,
                             body.get("syllables") is True)
        return ok({"result": True})

    @routes.get("/api/lyrics/versions")
    async def lyrics_versions(req):
        """Letras do LRCLIB para a musica, com quanto cada uma bate com a voz."""
        s = srv.lib.song(int(req.query.get("song_id", "0")))
        if not s or not s["dir"]:
            raise web.HTTPNotFound(text="música não encontrada")
        if not prepmod.available():
            raise web.HTTPServiceUnavailable(text="este servidor não tem o ambiente de preparo")
        loop = asyncio.get_running_loop()
        try:
            vs = await loop.run_in_executor(None, srv.prep.lyrics_versions, Path(s["dir"]))
        except Exception as e:
            raise web.HTTPBadGateway(text=f"não consegui buscar as versões: {e}"[:300])
        return ok(vs)

    @routes.post("/api/upload")
    async def upload(req):
        reader = await req.multipart()
        field = await reader.next()
        name = Path(field.filename or "").name
        if Path(name).suffix.lower() not in prepmod.AUDIO_EXT:
            raise web.HTTPBadRequest(text="não é um arquivo de áudio")
        prepmod.INBOX.mkdir(exist_ok=True)
        dest = prepmod.INBOX / name
        tmp = dest.with_name(dest.name + ".part")
        with open(tmp, "wb") as f:
            while chunk := await field.read_chunk(1 << 16):
                f.write(chunk)
        tmp.replace(dest)
        if prepmod.available():
            srv.prep.submit(dest)
        return ok({"result": str(dest)})

    @routes.post("/api/search")
    async def search(req):
        q = (await req.json()).get("q", "")
        loop = asyncio.get_running_loop()
        res, errs = await loop.run_in_executor(None, srv.dl.search, q)
        return ok({"results": res, "errors": errs})

    @routes.post("/api/fetch")
    async def fetch(req):
        key = (await req.json())["key"]
        if srv._fetches.get(key, {}).get("state") in ("downloading", "preparing"):
            return ok({"result": "já em andamento"})
        srv._fetches[key] = {"state": "downloading", "error": "baixando"}
        srv._bump()

        def work():
            try:
                path, _a, _t = srv.dl.download(key)
            except Exception as e:
                srv._fetches[key] = {"state": "error", "error": str(e)[:200]}
                srv._bump()
                return
            if prepmod.available():
                srv._fetches[key] = {"state": "preparing", "path": str(path), "error": ""}
                srv.prep.submit(path)
            else:
                srv._fetches[key] = {"state": "downloaded", "path": str(path),
                                     "error": "baixada, sem ambiente para preparar"}
            srv._bump()
        threading.Thread(target=work, daemon=True).start()
        return ok({"result": "ok"})

    @routes.post("/api/covers")
    async def covers_(req):
        threading.Thread(target=srv.banner_pass, args=(True,), daemon=True).start()
        return ok({"result": "ok"})

    app = web.Application(client_max_size=500 * 1024 * 1024, middlewares=[only_the_app])
    app.add_routes(routes)
    return app


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--db", type=Path, default=None, help="banco alternativo (testes)")
    ap.add_argument("--host", action="append",
                    help="endereco para escutar (padrao: 127.0.0.1 e o IP do Tailscale)")
    ap.add_argument("--jamendo", default=None,
                    help="client_id do Jamendo (padrao: o salvo nas configuracoes do cliente)")
    ap.add_argument("--youtube", default=None,
                    help="endereco da API do YouTube (padrao: o salvo nas configuracoes do cliente)")
    args = ap.parse_args()

    LOG.parent.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [RotatingFileHandler(LOG, maxBytes=2_000_000, backupCount=3,
                                                           encoding="utf-8")]
    if sys.stdout is not None:                     # pythonw nao tem console
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    hosts = args.host or ["127.0.0.1"]
    if not args.host:
        ts = local_addresses().get("tailscale")
        if ts:
            hosts.append(ts)
        else:
            log.warning("Tailscale não encontrado: escutando só em 127.0.0.1")
    if args.jamendo is None:
        from engine.settings_store import SettingsStore
        args.jamendo = SettingsStore().last("jamendo", "") or ""
    if args.youtube is None:
        from engine.settings_store import SettingsStore
        args.youtube = SettingsStore().last("youtube_api", None) or "http://localhost:8090"
    srv = Server(args.jamendo, args.db, args.youtube)
    copy = srv.lib.backup_daily()          # antes de qualquer festa do dia
    if copy:
        log.info("cópia de segurança do banco em %s", copy)
    srv.lib.scan()
    threading.Thread(target=srv.banner_pass, daemon=True).start()
    log.info("servidor no ar em %s, porta %d, %d músicas", ", ".join(hosts), args.port,
             len(srv.lib.songs()))
    web.run_app(build_app(srv), host=hosts, port=args.port, print=None,
                access_log=None, handle_signals=sys.stdout is not None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
