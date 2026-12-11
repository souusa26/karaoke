"""Cliente do servidor (karaoke-server/api.py), para usar o app fora de casa
pelo Tailscale.

Mesma cara da Library, do Preparer e do Downloader do modo local: as telas
nao sabem se estao falando com o banco local ou com o servidor. A musica toca
sempre no notebook: na hora de cantar, os arquivos do pacote sao baixados
para data/cache/<id> (WAV chega como FLAC, sem perda) e so baixam de novo se
mudarem no servidor.

Mudancas feitas por outros (convidados, preparo no servidor) chegam por uma
consulta leve a cada 2 s em /api/state, que so devolve um numero de versao.
"""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from types import SimpleNamespace

from .paths import CLIENT_DIR

CACHE = CLIENT_DIR / "data" / "cache"
TIMEOUT = 15


class ServerError(RuntimeError):
    pass


def normalize_base(addr: str) -> str:
    addr = addr.strip().rstrip("/")
    if not addr:
        return ""
    if "://" not in addr:
        addr = "http://" + addr
    u = urllib.parse.urlsplit(addr)
    if u.port is None:
        addr = f"{u.scheme}://{u.hostname}:8765"
    return addr


class Http:
    def __init__(self, base: str) -> None:
        self.base = normalize_base(base)

    def _open(self, path: str, data: bytes | None = None, headers: dict | None = None,
              timeout: float = TIMEOUT):
        req = urllib.request.Request(self.base + path, data=data, headers=headers or {})
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            msg = e.read().decode("utf-8", "replace")[:200]
            raise ServerError(f"servidor recusou ({e.code}): {msg}") from e
        except (urllib.error.URLError, OSError) as e:
            raise ServerError(f"servidor fora do alcance: {getattr(e, 'reason', e)}") from e

    def get(self, path: str, timeout: float = TIMEOUT):
        with self._open(path, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def post(self, path: str, body: dict, timeout: float = 60):
        data = json.dumps(body, ensure_ascii=False, default=float).encode("utf-8")
        with self._open(path, data, {"Content-Type": "application/json"}, timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def download(self, path: str, dest: Path, timeout: float = 600) -> None:
        tmp = dest.with_name(dest.name + ".part")
        with self._open(path, timeout=timeout) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)
        tmp.replace(dest)

    def upload(self, path: str, file: Path, timeout: float = 600):
        boundary = uuid.uuid4().hex
        head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                f"filename=\"{file.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
        body = head + file.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        with self._open(path, body, {"Content-Type": f"multipart/form-data; boundary={boundary}"},
                        timeout) as r:
            return json.loads(r.read().decode("utf-8"))


class RemoteLibrary:
    """Mesmos metodos da engine.library.Library, por HTTP."""

    def __init__(self, http: Http) -> None:
        self.http = http
        self.lock = threading.RLock()          # compatibilidade: nada a travar aqui
        self.listeners: list = []
        self.db = SimpleNamespace(path=f"servidor {http.base}")
        self._session: dict = {"id": 0, "token": "------"}
        # Leituras guardadas: as telas releem listas a cada aviso, e uma ida ao
        # servidor pela internet custa dezenas de ms. A vigia recarrega isto
        # fora da thread da interface quando a versao muda; escrita limpa.
        self._stale: dict = {}                 # ultima resposta boa de cada leitura
        self._cache: dict = {}
        self._cache_lock = threading.Lock()

    CACHED = ("songs", "queue", "next_item", "singers", "songs_with_runs")

    def prefetch(self) -> None:
        fresh = {}
        for m in self.CACHED:
            args = ("",) if m == "songs" else ()
            fresh[(m, args)] = self._rpc(m, *args)
        with self._cache_lock:
            self._cache = fresh
            self._stale.update(fresh)

    def _cached(self, method: str, *args):
        with self._cache_lock:
            if (method, args) in self._cache:
                return self._cache[(method, args)]
        try:
            res = self._rpc(method, *args)
        except ServerError:
            # servidor fora do ar (internet oscilando): as telas continuam com a
            # ultima resposta boa em vez de quebrar; nada e gravado assim
            with self._cache_lock:
                if (method, args) in self._stale:
                    return self._stale[(method, args)]
            return None if method == "next_item" else []
        with self._cache_lock:
            self._cache[(method, args)] = res
            self._stale[(method, args)] = res
        return res

    def _invalidate(self) -> None:
        with self._cache_lock:
            self._cache = {}

    def changed(self) -> None:
        for fn in list(self.listeners):
            try:
                fn()
            except Exception:
                pass

    def _rpc(self, method: str, *args, **kwargs):
        # argumentos com nome tambem vao (a pagina do celular usa: requested_by,
        # partner, limit). Sem isso a chamada quebrava so no modo servidor.
        body = {"method": method, "args": list(args)}
        if kwargs:
            body["kwargs"] = kwargs
        r = self.http.post("/api/rpc", body)
        if "error" in r:
            raise ValueError(r["error"])
        return r["result"]

    # ---- musicas: "dir" vira a pasta do cache local --------------------------

    def _local(self, s: dict | None) -> dict | None:
        if not s:
            return s
        s = dict(s)
        s["server_dir"] = s.get("dir")
        s["dir"] = str(CACHE / str(s["id"]))
        if s.get("has_banner"):
            v = int(s.get("updated_at") or 0)
            s["banner_url"] = f"{self.http.base}/api/songs/{s['id']}/file/banner.jpg?v={v}"
        return s

    def songs(self, query: str = "") -> list[dict]:
        rows = self._cached("songs", "")
        if query.strip():
            from .library import server_db
            q = server_db.normalize_name(query)
            rows = [s for s in rows
                    if q in server_db.normalize_name(f"{s['title']} {s['artist'] or ''}")]
        return [self._local(s) for s in rows]

    def song(self, song_id: int) -> dict | None:
        return self._local(self._rpc("song", song_id))

    def song_by_dir(self, d: Path) -> dict | None:
        d = Path(d)
        if d.parent.resolve() == CACHE.resolve() and d.name.isdigit():
            return self.song(int(d.name))
        return None

    def scan(self) -> int:
        n = self._rpc("scan")
        self._invalidate()
        self.changed()
        return n

    def reset_ranking(self) -> int:
        r = self.http.post("/api/ranking/reset", {})
        self._invalidate()
        self.changed()
        return int(r.get("result", 0))

    def trash_song(self, song_id: int, inbox=None) -> Path:
        r = self.http.post("/api/trash", {"song_id": song_id})
        if "error" in r:
            raise ValueError(r["error"])
        self._invalidate()
        self.changed()
        return Path(r["result"])

    @property
    def session(self) -> dict:
        return dict(self._session)

    def new_session(self) -> dict:
        self._session = self._rpc("new_session")
        self._invalidate()
        self.changed()
        return self.session

    # ---- o resto e repasse direto ----------------------------------------------

    def _pass(name):  # noqa: N805 (fabrica de metodos)
        def f(self, *args, **kwargs):
            if name in RemoteLibrary.CACHED and not kwargs:
                return self._cached(name, *args)
            res = self._rpc(name, *args, **kwargs)
            if name in ("enqueue", "set_queue_state", "remove", "move", "save_performance", "rename_song"):
                self._invalidate()
                self.changed()
            return res
        f.__name__ = name
        return f

    singers = _pass("singers")
    suggest_singers = _pass("suggest_singers")
    save_performance = _pass("save_performance")
    best_before = _pass("best_before")
    songs_with_runs = _pass("songs_with_runs")
    queue = _pass("queue")
    enqueue = _pass("enqueue")
    set_queue_state = _pass("set_queue_state")
    remove = _pass("remove")
    move = _pass("move")
    next_item = _pass("next_item")
    my_queue = _pass("my_queue")
    singer_id = _pass("singer_id")
    rename_song = _pass("rename_song")

    def ranking(self, song_id=None, session_only: bool = False, *a, **kw):
        return self._rpc("ranking", song_id, session_only, *a, **kw)

    def rank_of(self, singer: str, session_only: bool = True) -> tuple[int, int]:
        r = self._rpc("rank_of", singer, session_only)
        return int(r[0]), int(r[1])

    del _pass


class RemotePreparer:
    """Preparo acontece no servidor; aqui so o estado e os pedidos."""

    def __init__(self, http: Http) -> None:
        self.http = http
        self.jobs: dict[str, dict] = {}
        self.pending: list[Path] = []      # atualizado pela vigia

    def refresh(self) -> None:
        self.pending = [Path(p["source"]) for p in self.http.get("/api/pending")]

    def pending_sources(self, known=None) -> list[Path]:
        return list(self.pending)

    def submit(self, src) -> None:
        self.http.post("/api/prepare", {"source": str(src)})

    def redo_lyrics_remote(self, song_id: int, text: str | None) -> None:
        self.http.post("/api/lyrics", {"song_id": song_id, "text": text})


class RemoteDownloader:
    def __init__(self, http: Http) -> None:
        self.http = http
        self._sources: list[str] = []

    def sources(self) -> list[str]:
        return list(self._sources)

    def set_jamendo(self, client_id: str) -> None:
        pass        # a chave vale no servidor (configuracoes do app no desktop)

    def set_youtube(self, api_url: str) -> None:
        pass        # idem: o endereco da API do YouTube vale no servidor

    def search(self, q: str):
        r = self.http.post("/api/search", {"q": q}, timeout=90)
        return r["results"], r["errors"]


class ServerClient:
    def __init__(self, base: str, on_change=None) -> None:
        self.http = Http(base)
        self.lib = RemoteLibrary(self.http)
        self.prep = RemotePreparer(self.http)
        self.dl = RemoteDownloader(self.http)
        self.fetches: dict[str, dict] = {}
        self.on_change = on_change or (lambda: None)
        self.online = False
        self.error = ""
        self.can_prepare = False
        self._version = -1
        self._stop = threading.Event()

    @property
    def base(self) -> str:
        return self.http.base

    # ---- vigia: uma consulta leve a cada 2 s ----------------------------------

    def start(self) -> None:
        threading.Thread(target=self._watch, daemon=True, name="servidor").start()

    def stop(self) -> None:
        self._stop.set()

    def poll(self) -> bool:
        """Uma consulta. Devolve True se algo mudou."""
        was = self.online
        try:
            if not was:
                h = self.http.get("/api/health", timeout=5)
                self.can_prepare = bool(h.get("prepare"))
            st = self.http.get("/api/state", timeout=5)
        except ServerError as e:
            self.online, self.error = False, str(e)
            return was
        self.online, self.error = True, ""
        self.lib._session = st.get("session") or self.lib._session
        self.prep.jobs = st.get("jobs", {})
        self.fetches = st.get("fetches", {})
        self.dl._sources = st.get("sources", [])
        if st["version"] != self._version or not was:
            try:
                self.lib.prefetch()
                self.prep.refresh()
            except ServerError as e:
                self.online, self.error = False, str(e)
                return was
            self._version = st["version"]
            return True
        # preparo em andamento: a barra precisa andar mesmo sem versao nova
        return any(j.get("state") == "running" for j in self.prep.jobs.values())

    def _watch(self) -> None:
        while not self._stop.is_set():
            if self.poll():
                self.lib.changed()
                self.on_change()
            self._stop.wait(2.0)

    # ---- arquivos da musica no cache ------------------------------------------

    def ensure_local(self, d: str | Path, progress=None) -> Path:
        """Garante os arquivos do pacote em data/cache/<id>. Baixa so o que
        faltar ou tiver mudado no servidor."""
        d = Path(d)
        if not (d.parent.resolve() == CACHE.resolve() and d.name.isdigit()):
            return d                                   # pasta local: nada a fazer
        sid = int(d.name)
        d.mkdir(parents=True, exist_ok=True)
        stamps_f = d / ".stamps.json"
        try:
            stamps = json.loads(stamps_f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stamps = {}
        files = self.http.get(f"/api/songs/{sid}/files")
        todo = [f for f in files
                if stamps.get(f["name"]) != [f["size"], f["mtime"]] or not (d / f["name"]).exists()]
        for i, f in enumerate(todo):
            if progress:
                progress(f"baixando do servidor: {f['name']} ({i + 1} de {len(todo)})")
            name = f["name"]
            if f.get("flac"):
                tmp = d / (Path(name).stem + ".flac")
                self.http.download(f"/api/songs/{sid}/file/{urllib.parse.quote(name)}?flac=1", tmp)
                import soundfile as sf
                data, sr = sf.read(str(tmp), dtype="float32", always_2d=True)
                part = d / (name + ".part.wav")
                sf.write(str(part), data, sr, subtype="FLOAT")
                part.replace(d / name)
                tmp.unlink(missing_ok=True)
            else:
                self.http.download(f"/api/songs/{sid}/file/{urllib.parse.quote(name)}", d / name)
            stamps[name] = [f["size"], f["mtime"]]
            stamps_f.write_text(json.dumps(stamps), encoding="utf-8")
        return d

    # ---- acoes que so existem no servidor --------------------------------------

    def fetch(self, key: str) -> None:
        self.http.post("/api/fetch", {"key": key})

    def upload(self, file: Path) -> str:
        """Envia o audio; devolve onde o servidor guardou (para nao apagar o
        mesmo arquivo quando app e servidor dividem a pasta musicas/)."""
        r = self.http.upload("/api/upload", file)
        return str((r or {}).get("result", ""))

    def refresh_covers(self) -> None:
        self.http.post("/api/covers", {})


__all__ = ["ServerClient", "ServerError", "normalize_base", "CACHE", "time"]
