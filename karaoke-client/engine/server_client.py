"""Cliente do servidor (karaoke-server/api.py), para usar o app fora de casa
pelo Tailscale.

Mesma cara da Library, do Preparer e do Downloader do modo local: as telas
nao sabem se estao falando com o banco local ou com o servidor. A musica toca
sempre no notebook: na hora de cantar, os arquivos do pacote sao baixados
para data/cache/<id> e so baixam de novo se mudarem no servidor.

Mudancas feitas por outros (convidados, preparo no servidor) chegam por uma
consulta leve a cada 2 s em /api/state, que so devolve um numero de versao.

Sem internet a festa continua (22/12/2026): a ultima biblioteca e a ultima fila
ficam em data/cache/catalogo.json, musica ja baixada toca do cache, e nota e
fila que nao chegaram ao servidor esperam em data/pendentes.json ate a conexao
voltar. Antes, cair no meio de uma musica perdia a nota e travava o fim dela.
"""

from __future__ import annotations

import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from types import SimpleNamespace

from .library import (callable_from, check_request, clean_feedback, is_package, mine_from,
                      order_with, party_from, server_db, suggest_from)
from .paths import CLIENT_DIR

CACHE = CLIENT_DIR / "data" / "cache"
TIMEOUT = 15
RPC_TIMEOUT = 10          # s. A interface espera por isto: com 60 a tela parava 1 min
SLOW_RPC = {"scan": 120}  # le todos os pacotes do servidor
DOWNLOAD_TRIES = 5        # cada tentativa continua de onde a anterior parou
OLD_SERVER = "o servidor do karaokê ainda está na versão anterior; quem organiza precisa desligar e ligar o servidor"


class ServerError(RuntimeError):
    pass


class OfflineError(ServerError):
    """Nao houve resposta: sem internet, servidor desligado ou queda no meio."""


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
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            why = getattr(e, "reason", e)
            code = getattr(why, "winerror", None) or getattr(why, "errno", None)
            raise OfflineError("servidor fora do alcance" + (f" (código {code})" if code else "")) from e

    def _json(self, path: str, data: bytes | None, headers: dict | None, timeout: float):
        with self._open(path, data, headers, timeout) as r:
            try:
                raw = r.read()
            except (OSError, http.client.HTTPException) as e:
                raise OfflineError("conexão caiu no meio da resposta") from e
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError as e:
            raise ServerError("resposta que não é do servidor do karaokê") from e

    def get(self, path: str, timeout: float = TIMEOUT):
        return self._json(path, None, None, timeout)

    def post(self, path: str, body: dict, timeout: float = 60):
        data = json.dumps(body, ensure_ascii=False, default=float).encode("utf-8")
        return self._json(path, data, {"Content-Type": "application/json"}, timeout)

    def download(self, path: str, dest: Path, timeout: float = 60) -> None:
        """Baixa e so entrega o arquivo INTEIRO. Conexao que cai no meio continua
        de onde parou (Range), ate DOWNLOAD_TRIES vezes.

        A leitura em blocos do urllib nao avisa quando o outro lado fecha antes da
        hora: medido em 22/12/2026, um arquivo cortado em 60% era aceito como
        bom, e a musica nao abria mais nem com a internet de volta."""
        tmp = dest.with_name(dest.name + ".part")
        tmp.unlink(missing_ok=True)
        why = ""
        for n in range(DOWNLOAD_TRIES):
            if n:
                time.sleep(min(0.5 * 2 ** n, 4.0))
            have = tmp.stat().st_size if tmp.exists() else 0
            try:
                with self._open(path, None, {"Range": f"bytes={have}-"} if have else None, timeout) as r:
                    going = have > 0 and r.status == 206
                    whole = re.search(r"/(\d+)$", r.headers.get("Content-Range", "")) if going else None
                    size = r.headers.get("Content-Length")
                    want = int(whole.group(1)) if whole else int(size) if size and not going else None
                    with open(tmp, "ab" if going else "wb") as f:
                        while chunk := r.read(1 << 16):
                            f.write(chunk)
            except OfflineError as e:
                why = str(e)
                continue
            except ServerError:
                if not have:
                    raise                       # recusado de cara: insistir nao adianta
                tmp.unlink(missing_ok=True)     # nao aceitou continuar: comeca de novo
                continue
            except (OSError, http.client.HTTPException) as e:
                why = "conexão caiu no meio"
                continue
            got = tmp.stat().st_size
            if want is None or got == want:
                tmp.replace(dest)
                return
            why = f"chegaram {got} de {want} bytes"
            if got > want:
                tmp.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
        raise OfflineError(f"download interrompido ({why})")

    def upload(self, path: str, file: Path, timeout: float = 600):
        boundary = uuid.uuid4().hex
        head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                f"filename=\"{file.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
        body = head + file.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        with self._open(path, body, {"Content-Type": f"multipart/form-data; boundary={boundary}"},
                        timeout) as r:
            return json.loads(r.read().decode("utf-8"))


def _read_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(p: Path, d: dict) -> None:
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".part")
        tmp.write_text(json.dumps(d, ensure_ascii=False, default=float), encoding="utf-8")
        tmp.replace(p)
    except OSError:
        pass                      # disco cheio nao pode parar a festa


def _intact(d: Path, name: str, st: list | None) -> bool:
    """O arquivo do cache esta inteiro? st = [tamanho e data no servidor,
    tamanho aqui]. Cache de antes de 22/12/2026 nao tem o terceiro numero:
    ai so o audio (que chega convertido) fica sem conferencia."""
    p = d / name
    if not st or not p.exists():
        return False
    want = st[2] if len(st) > 2 else None if name.endswith(".wav") else st[0]
    return want is None or p.stat().st_size == want


def ready_offline(song_id: int) -> bool:
    """A musica toca agora, mesmo sem internet?"""
    d = CACHE / str(int(song_id))
    stamps = _read_json(d / ".stamps.json")
    return bool(stamps) and is_package(d) and all(_intact(d, n, st) for n, st in stamps.items())


class Outbox:
    """O que aconteceu sem conexao e o servidor ainda nao sabe: notas, fila e
    feedback, em disco e na ordem. Sobrevive a fechar o app."""

    # onde fica o id do item da fila nos argumentos de cada metodo
    ITEM_ARG = {"set_queue_state": 0, "remove": 0, "requeue": 0, "move": 0, "start_singing": 3}
    # e onde vai a idade (age_s) do que precisa entrar com a hora em que aconteceu
    AGE_ARG = {"save_performance": 2, "save_feedback": 0}

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        d = _read_json(path)
        self.items: list[dict] = d.get("items") or []
        self.refused: list[dict] = d.get("refused") or []   # o servidor nao aceitou: fica para conferir

    def __len__(self) -> int:
        return len(self.items)

    def notes(self) -> int:
        return sum(it["method"] == "save_performance" for it in self.items)

    def _save(self) -> None:
        if self.items or self.refused or self.path.exists():
            _write_json(self.path, {"items": self.items, "refused": self.refused})

    def add(self, method: str, *args, tmp: int | None = None) -> None:
        with self._lock:
            self.items.append({"method": method, "args": list(args), "at": time.time(),
                               **({"tmp": tmp} if tmp is not None else {})})
            self._save()

    def send(self, rpc) -> int:
        """Manda em ordem e para se a conexao cair de novo. Devolve quantas notas
        chegaram. O servidor reconhece nota repetida (resposta que se perdeu)."""
        notes = 0
        while True:
            with self._lock:
                if not self.items:
                    return notes
                it = self.items[0]
            args, k = list(it["args"]), self.AGE_ARG.get(it["method"])
            if k is not None:
                args[k] = {**args[k], "age_s": round(max(0.0, time.time() - it["at"]), 1)}
            try:
                res = rpc(it["method"], *args)
            except OfflineError:
                return notes
            except (ServerError, ValueError) as e:
                with self._lock:
                    self.refused.append({**it, "error": str(e)[:200]})
            else:
                notes += it["method"] == "save_performance"
                if "tmp" in it and isinstance(res, dict) and res.get("id"):
                    self._rename(it["tmp"], res["id"])
            with self._lock:
                self.items.pop(0)
                self._save()

    def _rename(self, tmp: int, real: int) -> None:
        """O pedido feito sem conexao ganhou o numero de verdade no servidor."""
        with self._lock:
            for it in self.items:
                k = self.ITEM_ARG.get(it["method"])
                if k is not None and len(it["args"]) > k and it["args"][k] == tmp:
                    it["args"][k] = real


class RemoteLibrary:
    """Mesmos metodos da engine.library.Library, por HTTP."""

    # Leituras que as telas repetem a cada aviso. "queue" com True traz a fila
    # inteira da festa: fila da TV, proximo, "minha fila" e historico saem dela
    # aqui mesmo, sem uma ida ao servidor para cada celular que consulta.
    READS = (("songs", ("",)), ("queue", (True,)), ("singers", ()), ("songs_with_runs", ()))

    def __init__(self, http: Http) -> None:
        self.http = http
        self.lock = threading.RLock()          # compatibilidade: nada a travar aqui
        self.listeners: list = []
        self.db = SimpleNamespace(path=f"servidor {http.base}")
        self._session: dict = {"id": 0, "token": "------"}
        # None: ainda nao falou com o servidor. False: sem conexao, e ninguem
        # espera a rede de novo ate a vigia dizer que voltou.
        self.online: bool | None = None
        # Leituras guardadas: uma ida ao servidor pela internet custa dezenas de
        # ms. A vigia recarrega isto fora da thread da interface quando a versao
        # muda; escrita limpa.
        self._stale: dict = {}                 # ultima resposta boa de cada leitura
        self._cache: dict = {}
        self._cache_lock = threading.Lock()
        self.outbox = Outbox(CACHE.parent / "pendentes.json")
        self._catalog = CACHE / "catalogo.json"
        d = _read_json(self._catalog)
        if d.get("base") == http.base:         # a ultima festa, para abrir sem internet
            self._session = d.get("session") or self._session
            for m, args in self.READS:
                if isinstance((d.get("reads") or {}).get(m), list):
                    self._stale[(m, args)] = d["reads"][m]

    def prefetch(self) -> None:
        fresh = {(m, args): self._rpc(m, *args) for m, args in self.READS}
        with self._cache_lock:
            self._cache = fresh
            self._stale.update(fresh)
        self._keep()

    def _keep(self) -> None:
        with self._cache_lock:
            reads = {m: self._stale[(m, args)] for m, args in self.READS if (m, args) in self._stale}
        _write_json(self._catalog, {"base": self.http.base, "session": self._session, "reads": reads})

    def _cached(self, method: str, *args):
        key = (method, args)
        with self._cache_lock:
            if key in self._cache:
                return self._cache[key]
            if self.online is not True and key in self.READS:
                # abrindo o app ou sem conexao: a ultima lista boa, na hora
                return self._stale.get(key, [])
        try:
            res = self._rpc(method, *args)
        except ServerError:
            # internet oscilando: as telas continuam com a ultima resposta boa em
            # vez de quebrar; nada e gravado assim
            with self._cache_lock:
                if key in self._stale:
                    return self._stale[key]
            if key in self.READS:
                return []
            raise
        with self._cache_lock:
            self._cache[key] = res
            self._stale[key] = res
        return res

    def _invalidate(self) -> None:
        with self._cache_lock:
            self._cache = {}

    def _edit_queue(self, fn) -> None:
        """Sem conexao, a fila guardada acompanha o que acontece nesta sala: sem
        isso a TV chamaria a mesma pessoa para sempre. fn recebe a lista copiada."""
        key = ("queue", (True,))
        with self._cache_lock:
            items = [dict(q) for q in self._stale.get(key) or []]
            fn(items)
            items.sort(key=lambda q: q.get("position") or 0)
            self._stale[key] = items
            self._cache.pop(key, None)
        self._keep()
        self.changed()

    def changed(self) -> None:
        for fn in list(self.listeners):
            try:
                fn()
            except Exception:
                pass

    def _rpc(self, method: str, *args, **kwargs):
        # argumentos com nome tambem vao (a pagina do celular usa: requested_by,
        # partner, limit). Sem isso a chamada quebrava so no modo servidor.
        if self.online is False:
            raise OfflineError("sem conexão com o servidor")
        body = {"method": method, "args": list(args)}
        if kwargs:
            body["kwargs"] = kwargs
        try:
            r = self.http.post("/api/rpc", body, timeout=SLOW_RPC.get(method, RPC_TIMEOUT))
        except OfflineError:
            self.online = False                # a vigia confirma e religa
            raise
        if "error" in r:
            raise ValueError(r["error"])
        return r["result"]

    def backup_daily(self) -> None:
        return None         # o banco e do servidor, que faz a copia dele

    def flush(self) -> None:
        pass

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
            q = server_db.normalize_name(query)
            rows = [s for s in rows
                    if q in server_db.normalize_name(f"{s['title']} {s['artist'] or ''}")]
        return [self._local(s) for s in rows]

    def song(self, song_id: int) -> dict | None:
        # a lista guardada acompanha o servidor (2 s) e poupa uma ida por clique
        known = next((s for s in self._cached("songs", "") if s["id"] == song_id), None)
        return self._local(known if known is not None else self._rpc("song", song_id))

    def song_by_dir(self, d: Path) -> dict | None:
        d = Path(d)
        if d.parent.resolve() != CACHE.resolve() or not d.name.isdigit():
            return None
        try:
            return self.song(int(d.name))
        except OfflineError:
            return {"id": int(d.name), "dir": str(d)}     # o bastante para guardar a nota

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

    def party_used(self) -> bool:
        return bool(self.queue(True))        # a fila ja esta aqui; abrir o app nao espera a internet

    def new_session(self) -> dict:
        self._session = self._rpc("new_session")
        self._invalidate()
        self.changed()
        return self.session

    # ---- fila: lida do que ja esta aqui ---------------------------------------

    def queue(self, include_done: bool = False) -> list[dict]:
        items = self._cached("queue", True)
        return [dict(q) for q in items if include_done or q["state"] in ("waiting", "ready", "singing")]

    def party_queue(self) -> dict:
        return party_from(self.queue(True))

    def callables(self) -> list[dict]:
        items = self.queue()
        if self.online is False:        # sem internet, a vez e de quem tem a musica aqui
            items = [q for q in items if ready_offline(q["song_id"])]
        return callable_from(items)

    def next_item(self) -> dict | None:
        return next(iter(self.callables()), None)

    def my_queue(self, singer: str) -> list[dict]:
        return mine_from(self.queue(True), singer)

    def singers(self) -> list[dict]:
        return self._cached("singers")

    def suggest_singers(self, name: str, limit: int = 4) -> list[str]:
        return suggest_from(self.singers(), name, limit)

    def songs_with_runs(self) -> list[dict]:
        return self._cached("songs_with_runs")

    # ---- gravacoes que valem mesmo sem conexao ----------------------------------

    def _write(self, name: str, *args, **kwargs):
        res = self._rpc(name, *args, **kwargs)
        self._invalidate()
        self.changed()
        return res

    def save_performance(self, song_id: int, singer: str, result: dict) -> int:
        """A nota nunca se perde. Devolve 0 quando ficou esperando a conexao."""
        try:
            return self._write("save_performance", song_id, singer, result)
        except ServerError:
            self.outbox.add("save_performance", song_id, singer, result)
            self.changed()
            return 0

    def save_feedback(self, item: dict) -> int:
        """Como a nota: devolve 0 quando ficou esperando a conexao."""
        item = clean_feedback(item)
        try:
            return self._rpc_new("save_feedback", item)
        except OfflineError:
            self.outbox.add("save_feedback", item)
            return 0

    def feedbacks(self, limit: int = 200) -> list[dict]:
        # sempre do servidor e so na memoria: guardada em disco, a lista fugia do PIN
        return self._rpc_new("feedbacks", limit)

    def _rpc_new(self, method: str, *args):
        """Pedido que um servidor de antes de 23/12/2026 nao conhece: diz o que fazer."""
        try:
            return self._rpc(method, *args)
        except OfflineError:
            raise
        except ServerError as e:
            raise ValueError(OLD_SERVER if "não permitido" in str(e) else str(e)) from e

    def enqueue(self, singer: str, song_id: int, requested_by: str = "notebook",
                partner: str = "") -> dict:
        try:
            return self._write("enqueue", singer, song_id, requested_by=requested_by, partner=partner)
        except OfflineError:
            pass
        items = self.queue(True)
        singer, partner = check_request(items, singer, partner, requested_by)
        song = next((s for s in self._cached("songs", "") if s["id"] == int(song_id)), None)
        if song is None:
            raise ValueError("música não encontrada")
        color = {server_db.normalize_name(s["name"]): s.get("color") for s in self.singers()}
        # numero negativo: provisorio, trocado pelo do servidor quando ele voltar
        new = min([q["id"] for q in items] + [0]) - 1
        self.outbox.add("enqueue", singer, song["id"], requested_by, partner, tmp=new)
        self._edit_queue(lambda q: q.append({
            "id": new, "position": max([x.get("position") or 0 for x in q] + [0]) + 1, "state": "waiting",
            "requested_by": requested_by, "song_id": song["id"], "singer": singer, "partner": partner or None,
            "color": color.get(server_db.normalize_name(singer)),
            "partner_color": color.get(server_db.normalize_name(partner)),
            "title": song["title"], "artist": song["artist"], "playable": song["playable"],
            "has_lyrics": song["has_lyrics"], "dir": song.get("dir")}))
        waiting = [q["id"] for q in self.queue() if q["state"] != "singing"]
        return {"id": new, "position": len(waiting), "place": len(waiting)}

    def set_queue_state(self, item_id: int, state: str) -> None:
        try:
            self._write("set_queue_state", item_id, state)
        except OfflineError:
            self.outbox.add("set_queue_state", item_id, state)
            self._edit_queue(lambda q: [x.update(state=state) for x in q if x["id"] == item_id])

    def remove(self, item_id: int) -> None:
        try:
            self._write("remove", item_id)
        except OfflineError:
            self.outbox.add("remove", item_id)
            self._edit_queue(lambda q: [x.update(state="skipped") for x in q if x["id"] == item_id])

    def requeue(self, item_id: int) -> None:
        try:
            self._write("requeue", item_id)
        except OfflineError:
            pass
        except ServerError:              # servidor de versao antiga: volta para o fim da fila
            self._write("set_queue_state", item_id, "waiting")
            return
        else:
            return

        def back(q: list[dict]) -> None:
            up = sorted(x.get("position") or 0 for x in q if x["state"] in ("waiting", "ready"))
            for x in q:
                if x["id"] == item_id:
                    x.update(state="waiting", position=up[0] + 0.5 if up else 1)
        self.outbox.add("requeue", item_id)
        self._edit_queue(back)

    def start_singing(self, singer: str = "", song_id: int | None = None, partner: str = "",
                      item_id: int | None = None) -> dict | None:
        try:
            return self._write("start_singing", singer, song_id, partner, item_id)
        except OfflineError:
            if item_id is None:
                raise                 # cantar pela biblioteca: sem item na fila, so a nota espera

        def sing(q: list[dict]) -> None:
            last = max([x.get("position") or 0 for x in q] + [0]) + 1
            for x in q:
                if x["id"] == item_id:
                    x.update(state="singing", position=last)
                elif x["state"] == "singing":
                    x["state"] = "done"
        self.outbox.add("start_singing", singer, song_id, partner, item_id)
        self._edit_queue(sing)
        return {"id": item_id}

    def move(self, item_id: int, to_index: int) -> None:
        try:
            self._write("move", item_id, to_index)
        except OfflineError:
            def put(q: list[dict]) -> None:
                pos = {n: i + 1 for i, n in enumerate(order_with(q, item_id, to_index))}
                for x in q:
                    x["position"] = pos.get(x["id"], x.get("position"))
            self.outbox.add("move", item_id, to_index)
            self._edit_queue(put)

    # ---- o resto e repasse direto ----------------------------------------------

    def clear_history(self) -> int:
        return self._write("clear_history")

    def rename_song(self, song_id: int, title: str, artist: str = "") -> dict:
        return self._write("rename_song", song_id, title, artist)

    def best_before(self, song_id: int, singer: str, exclude_id: int) -> float | None:
        return self._rpc("best_before", song_id, singer, exclude_id)

    def singer_id(self, name: str) -> int:
        return self._rpc("singer_id", name)

    def ranking(self, song_id: int | None = None, session_only: bool = False,
                limit: int = 50, difficulty: str | None = None) -> list[dict]:
        # o nivel so vai quando ha o que separar: servidor antigo nao conhece o filtro
        return self._cached("ranking", song_id, session_only, limit, *([difficulty] if difficulty else []))

    def levels_sung(self, session_only: bool = False) -> list[str]:
        try:
            return self._cached("levels_sung", session_only)
        except ServerError:              # sem conexao, ou servidor antigo: sem separar
            return []

    def rank_of(self, singer: str, session_only: bool = True,
                difficulty: str | None = None) -> tuple[int, int]:
        r = self._rpc("rank_of", singer, session_only, *([difficulty] if difficulty else []))
        return int(r[0]), int(r[1])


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

    def redo_lyrics_remote(self, song_id: int, text: str | None, lrclib_id: int | None = None,
                           syllables: bool = False) -> None:
        self.http.post("/api/lyrics", {"song_id": song_id, "text": text, "lrclib_id": lrclib_id,
                                       "syllables": bool(syllables)})

    def lyrics_versions_remote(self, song_id: int) -> list[dict]:
        # a primeira consulta transcreve a voz no servidor: pode levar um tempo
        return self.http.get(f"/api/lyrics/versions?song_id={int(song_id)}", timeout=300)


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
    def __init__(self, base: str, on_change=None, on_note=None) -> None:
        self.http = Http(base)
        self.lib = RemoteLibrary(self.http)
        self.prep = RemotePreparer(self.http)
        self.dl = RemoteDownloader(self.http)
        self.fetches: dict[str, dict] = {}
        self.on_change = on_change or (lambda: None)
        self.on_note = on_note or (lambda msg: None)     # aviso curto para a tela
        self.error = ""
        self.can_prepare = False
        self.can_ogg = False                 # o servidor sabe mandar o audio mais leve
        self._version = -1
        self._down = 0                       # consultas seguidas sem resposta
        self._stop = threading.Event()
        self._song_locks: dict[int, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    @property
    def base(self) -> str:
        return self.http.base

    @property
    def online(self) -> bool:
        return self.lib.online is True

    def pending_notes(self) -> int:
        return self.lib.outbox.notes()

    # ---- vigia: uma consulta leve a cada 2 s ----------------------------------

    def start(self) -> None:
        threading.Thread(target=self._watch, daemon=True, name="servidor").start()

    def stop(self) -> None:
        self._stop.set()

    def poll(self) -> bool:
        """Uma consulta. Devolve True se algo mudou."""
        was = self.lib.online
        try:
            if was is not True:
                h = self.http.get("/api/health", timeout=5)
                self.can_prepare, self.can_ogg = bool(h.get("prepare")), bool(h.get("ogg"))
            st = self.http.get("/api/state", timeout=5)
            self.lib.online, self.error = True, ""
            self.lib._session = st.get("session") or self.lib._session
            self.prep.jobs = st.get("jobs", {})
            self.fetches = st.get("fetches", {})
            self.dl._sources = st.get("sources", [])
            sent = self.lib.outbox.send(self.lib._rpc) if len(self.lib.outbox) else 0
            if st["version"] != self._version or was is not True or sent:
                self.lib.prefetch()
                self.prep.refresh()
                self._version = st["version"]
                back, self._down = self._down >= 2, 0
                if back or sent:
                    self.on_note(("Conexão de volta" if back else "Tudo em dia")
                                 + (f": {sent} nota(s) guardada(s) aqui entraram no ranking" if sent else ""))
                return True
        except ServerError as e:
            self.lib.online, self.error = False, str(e)
            self._down += 1
            if self._down == 2:              # uma falha so pode ser um soluco da rede
                self.on_note("Sem conexão com o servidor. As músicas já baixadas continuam tocando, "
                             "e as notas entram no ranking quando a conexão voltar")
            return was is not False
        self._down = 0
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
        faltar ou tiver mudado no servidor. Sem conexao, serve o que ja esta aqui."""
        d = Path(d)
        if not (d.parent.resolve() == CACHE.resolve() and d.name.isdigit()):
            return d                                   # pasta local: nada a fazer
        sid = int(d.name)
        with self._locks_guard:                        # a mesma musica pode estar vindo pela fila
            lock = self._song_locks.setdefault(sid, threading.Lock())
        with lock:
            return self._ensure(d, sid, progress)

    def _ensure(self, d: Path, sid: int, progress) -> Path:
        try:
            if self.lib.online is False:
                raise OfflineError("sem conexão com o servidor")
            files = self.http.get(f"/api/songs/{sid}/files", timeout=RPC_TIMEOUT)
        except OfflineError:
            if ready_offline(sid):
                return d
            raise OfflineError("sem conexão com o servidor, e esta música ainda não foi baixada "
                               "neste computador") from None
        d.mkdir(parents=True, exist_ok=True)
        stamps_f = d / ".stamps.json"
        stamps = _read_json(stamps_f)
        todo = [f for f in files
                if (stamps.get(f["name"]) or [])[:2] != [f["size"], f["mtime"]]
                or not _intact(d, f["name"], stamps.get(f["name"]))]
        for i, f in enumerate(todo):
            if progress:
                progress(f"baixando do servidor: {f['name']} ({i + 1} de {len(todo)})")
            name = f["name"]
            url = f"/api/songs/{sid}/file/{urllib.parse.quote(name)}"
            if f.get("flac"):
                self._fetch_audio(url, d / name)
            else:
                self.http.download(url, d / name)
                if (d / name).stat().st_size != f["size"]:
                    raise ServerError(f"{name} chegou diferente do que está no servidor; tente de novo")
            stamps[name] = [f["size"], f["mtime"], (d / name).stat().st_size]
            _write_json(stamps_f, stamps)
        return d

    def _fetch_audio(self, url: str, dest: Path) -> None:
        """Audio comprimido na rede, WAV de 16 bits no cache.

        Medido em 22/12/2026 numa musica de 160 s (instrumental e voz): 31,6 MB em
        FLAC, 8,8 MB em Vorbis de qualidade 0,7, com o mesmo tamanho e sem
        deslocamento. A musica de origem ja vem comprimida, entao a diferenca nao
        se ouve. O cache em 32 bits (113 MB) guardava o dobro do necessario."""
        import numpy as np
        import soundfile as sf
        fmt = "ogg" if self.can_ogg else "flac"
        tmp, part = dest.with_suffix("." + fmt), dest.with_name(dest.name + ".part.wav")
        self.http.download(url + ("?fmt=ogg" if fmt == "ogg" else "?flac=1"), tmp)
        data, sr = sf.read(str(tmp), dtype="float32", always_2d=True)
        sf.write(str(part), np.clip(data, -1.0, 1.0), sr, subtype="PCM_16")
        part.replace(dest)
        tmp.unlink(missing_ok=True)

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


__all__ = ["ServerClient", "ServerError", "OfflineError", "normalize_base", "CACHE", "time"]
