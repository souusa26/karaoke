"""Ponte das telas fora da musica: biblioteca, fila, resultado, ranking e
configuracoes. Tudo em modo local (ver engine/library.py).

Avisos que chegam de outras threads (pagina dos convidados, preparo) viram
um sinal Qt; o QML so recarrega listas quando esse sinal chega, nunca por
tique.
"""

from __future__ import annotations

import json
import math
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QImage
from PySide6.QtQuick import QQuickImageProvider

from engine import covers, plain
from engine import preparer as prepmod
from engine.downloader import DEFAULT_YOUTUBE_API, Downloader
from engine.guest_server import DEFAULT_PORT, GuestServer, local_addresses  # leve: aiohttp so no start
from engine.library import SONG_ORDERS, TRASH, Library, sort_songs
from engine.photos import PhotoStore
from engine.pin import PinGuard
from engine.server_client import ServerClient, ServerError, ready_offline
from engine.open_library import GuestFetcher, OpenDownloader
from engine.paths import CLIENT_DIR
import loudness  # shared/, depois de engine.paths
from scoring import DIFFICULTY_LABEL


class QrProvider(QQuickImageProvider):
    """image://qr/<texto>: QR em preto no branco, com margem de 4 modulos."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, id_, size, requested):  # noqa: N802 (API Qt)
        import qrcode
        from urllib.parse import unquote
        qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
        qr.add_data(unquote(id_))
        qr.make(fit=True)
        m = qr.get_matrix()
        n = len(m)
        scale = 12
        img = QImage(n * scale, n * scale, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        black = QColor("black").rgb()
        for y, row in enumerate(m):
            for x, v in enumerate(row):
                if v:
                    for dy in range(scale):
                        for dx in range(scale):
                            img.setPixel(x * scale + dx, y * scale + dy, black)
        if size is not None:
            size.setWidth(img.width()); size.setHeight(img.height())
        return img


OFFLINE_MSG = "Sem conexão com o servidor agora. Tente de novo em instantes"
PREFETCH_AHEAD = 3        # musicas da fila baixadas antes da hora, para uma queda nao parar a festa
PARTY_OLD_S = 12 * 3600      # festa aberta ha mais que isto: provavelmente e outra
# Quanto tempo outro toque em chamar ainda e toque duplo: enquanto a musica abre, e
# depois que o nome (ou o erro) aparece na tela
SECOND_TOUCH_S = {"loading": 8.0, "ready": 2.5, "error": 0.8}


def names(q: dict) -> str:
    """Quem pediu: "Ana", ou "Ana & Bia" na dupla."""
    return (q.get("singer") or "?") + (f" & {q['partner']}" if q.get("partner") else "")


def _offline_safe(fn):
    """Acao do usuario em modo servidor com a internet fora: vira aviso na tela
    em vez de erro solto (e o app segue usavel)."""
    import functools

    @functools.wraps(fn)
    def wrap(self, *a):
        try:
            return fn(self, *a)
        except ServerError:
            self.toast.emit(OFFLINE_MSG)
            return None
    return wrap


class AppBridge(QObject):
    libraryChanged = Signal()
    warmChanged = Signal()            # "Preparar todas as musicas" (de qualquer thread)
    sylChanged = Signal()             # "Silabas em todas" (de qualquer thread)
    queueChanged = Signal()
    rankingChanged = Signal()
    resultChanged = Signal()
    resultInfoChanged = Signal()      # nota gravada: posicao e recorde, sem refazer a revelacao
    settingsChanged = Signal()
    singerChanged = Signal()
    remoteChanged = Signal()
    bannerRevChanged = Signal()
    navigate = Signal(str)            # pede ao QML para trocar de tela
    toast = Signal(str)
    _ping = Signal()                  # de qualquer thread para a da interface
    _note = Signal(str)               # aviso vindo de outra thread
    photosChanged = Signal()          # foto de convidado nova ou removida (de qualquer thread)
    guestQueued = Signal("QVariantMap")   # convidado entrou na fila: aviso com foto na TV
    remoteCommand = Signal(str, "QVariantMap")   # controle do celular -> QML (tela, setas, musica)
    lyricsVersionsReady = Signal(int, "QVariantList", str)   # musica, versoes, erro
    _rankReset = Signal(int)                     # da thread do servidor: ranking zerado pelo celular
    _remoteRaw = Signal(str, str)                # da thread do servidor: comando e argumento em JSON
    _queuedRaw = Signal(int)              # id do pedido, vindo da thread do servidor
    _withdrawnRaw = Signal(str, str)      # nome e musica de quem desistiu, idem
    _written = Signal(object)             # gravacao da festa terminou (da thread que grava)
    askCut = Signal("QVariantMap")        # a TV pergunta antes de cortar quem esta cantando

    def __init__(self, audio, perform, store, demo: bool = False,
                 db_path: Path | None = None, port: int = DEFAULT_PORT,
                 offline: bool = False, server: str = "") -> None:
        super().__init__()
        self._offline = offline
        self._audio, self._perform, self._store, self._demo = audio, perform, store, demo
        # Com endereco de servidor: biblioteca, preparo e downloads ficam no
        # desktop (karaoke-server/api.py), acessado pelo Tailscale
        self.server: ServerClient | None = None
        if server:
            self.server = ServerClient(server, on_change=self._ping.emit, on_note=self._note.emit)
            self.lib = self.server.lib
            self.prep = self.server.prep
            perform.prefetch = lambda d: self.server.ensure_local(d, self._note.emit)
        else:
            self.lib = Library(db_path) if db_path else Library()
            self.prep = prepmod.Preparer(on_change=self._ping.emit)
        self.photos = PhotoStore(Path(db_path).parent / "photos") if db_path else PhotoStore()
        self.photos.listeners.append(self.photosChanged.emit)
        self.photosChanged.connect(self.rankingChanged)
        self.photosChanged.connect(self.queueChanged)
        self.photosChanged.connect(self.settingsChanged)
        self.guest = GuestServer(self.lib, port, self.photos)
        self.pin = PinGuard(store)
        self._query = ""
        self._singer = store.last("singer", "") or ""
        self._current_item: dict | None = None
        self._perf_state = "empty"        # estado anterior da musica
        self._failed: dict[int, int] = {}      # pedido que nao abriu -> quantas vezes
        self._state_at = 0.0                   # quando a musica entrou no estado de agora
        self._last_touch: tuple = ((), 0.0)    # ultimo pedido do controle, contra toque duplo
        self._asked: tuple = ()                # o que fazer se a TV responder "Parar e chamar"
        self._on_stage = store.last("on_stage", {}) or {}     # quem estava na vez quando o app fechou
        self._result: dict = {}
        self._result_info: dict = {}
        # modo servidor: uma thread so, para a fila e a nota chegarem na ordem
        self._writer = ThreadPoolExecutor(1, "gravar-festa") if server else None
        self._written.connect(self._on_written)
        # busca na internet e downloads
        self.dl = self.server.dl if self.server else Downloader(store.last("jamendo", "") or "",
                                                                  store.last("youtube_api", None) or DEFAULT_YOUTUBE_API)
        self._remote: list[dict] = []
        self._remote_q = ""
        self._remote_busy = False
        self._remote_errors: list[str] = []
        self._downloads: dict[str, dict] = {}     # chave do resultado -> estado
        # convidados: busca e download pelo YouTube (API Go), sem aprovacao, com limites
        self.guest_fetch = GuestFetcher(OpenDownloader(store.last("jamendo", "") or "",
                                                       store.last("youtube_api", None) or DEFAULT_YOUTUBE_API),
                                        self._guest_deliver, is_ready=self._guest_ready)
        self.guest_fetch.enabled = bool(store.last("guest_downloads", True))
        self.guest.fetcher = self.guest_fetch
        self.guest.on_enqueue = lambda r: self._queuedRaw.emit(int(r.get("id") or 0))
        self._queuedRaw.connect(self._announce_queued)
        self.guest.on_withdraw = self._withdrawnRaw.emit
        self._withdrawnRaw.connect(lambda who, title: self.toast.emit(f"{who} desistiu de \"{title}\""))
        self._screen = "library"
        self.guest.remote = _Remote(self)
        self.guest.can_duet = lambda: self._audio.hasMic2
        self._remoteRaw.connect(self._on_remote)
        self._rankReset.connect(self._on_rank_reset)
        # capas: uma passada por vez, numa thread
        self._banner_lock = threading.Lock()
        self._banner_rev = 0
        self._banner_status = ""
        # agrega rajadas de avisos em uma recarga (no maximo 5 por segundo)
        self._debounce = QTimer(self, singleShot=True, interval=200)
        self._debounce.timeout.connect(self._reload)
        self._ping.connect(self._debounce.start)
        self.lib.listeners.append(self._ping.emit)
        self._note.connect(self.toast)
        perform.stateChanged.connect(self._on_perform_state)
        perform.notice.connect(self.toast)
        if self.server:
            self.server.start()        # a vigia faz a primeira leitura
            return
        self._resume_turn()
        # varredura fora da thread da interface; avisa pelo _ping quando achar
        def first_scan():
            self.lib.scan()
            self._banner_pass()
        threading.Thread(target=first_scan, daemon=True, name="scan").start()

    def start_guest_server(self) -> None:
        self.guest.start()
        self.settingsChanged.emit()

    def shutdown(self) -> None:
        self.guest.stop()
        if self.server:
            self.server.stop()
        self.lib.flush()

    def backup_database(self) -> None:
        """Copia do banco do dia, fora da interface (modo local; no modo
        servidor quem copia e o servidor)."""
        threading.Thread(target=self.lib.backup_daily, daemon=True, name="copia-do-banco").start()

    def _reload(self) -> None:
        if self.server:
            self.settingsChanged.emit()          # conexao e "pode preparar"
            self._prefetch_next()
            if self._on_stage and self.lib.online is not None:
                self._resume_turn()
        # Pacote que terminou de preparar entra na biblioteca (no servidor, ele cuida)
        if not self.server and any(j["state"] == "done" and not j.get("registered") for j in self.prep.jobs.values()):
            for j in self.prep.jobs.values():
                if j["state"] == "done":
                    j["registered"] = True
            self.lib.scan()
            self.start_banner_pass()
        self.libraryChanged.emit()
        self.queueChanged.emit()
        self.rankingChanged.emit()
        self.remoteChanged.emit()
        self.bannerRevChanged.emit()

    # ==== cantor da vez ======================================================

    @Property(str, notify=singerChanged)
    def singer(self) -> str:
        return self._singer

    @Slot(str)
    def setSinger(self, name: str) -> None:
        name = " ".join(name.split())[:40]
        if name != self._singer:
            self._singer = name
            self._store.set_last(singer=name)
            self.singerChanged.emit()

    @Property("QVariantList", notify=queueChanged)
    def singers(self) -> list:
        return [s["name"] for s in self.lib.singers()]

    # ==== biblioteca =========================================================

    @Property(str, notify=libraryChanged)
    def query(self) -> str:
        return self._query

    @Slot(str)
    def search(self, q: str) -> None:
        self._query = q
        self.libraryChanged.emit()

    def _known_sources(self) -> set[str]:
        out = set()
        if self.server:
            return out            # o servidor ja filtra
        for s in self.lib.songs():
            try:
                meta = json.loads((Path(s["dir"]) / "meta.json").read_text(encoding="utf-8"))
                if meta.get("source"):
                    out.add(Path(meta["source"]).name)
            except (OSError, ValueError, TypeError):
                pass
        return out

    @Property("QVariantList", notify=libraryChanged)
    def songs(self) -> list:
        """Pacotes prontos e, se houver o ambiente do servidor nesta maquina,
        os audios da pasta musicas/ que ainda nao foram preparados."""
        out = []
        try:
            found = self.lib.songs(self._query)
            self._last_songs = found
        except ServerError:              # servidor fora do ar: mostra a ultima lista
            found = getattr(self, "_last_songs", [])
        cut_off = bool(self.server and self.lib.online is False)      # sem internet agora
        for s in sort_songs(found, self.libraryOrder):
            out.append({
                "id": s["id"], "title": s["title"], "artist": s["artist"] or "",
                "duration": s["duration_s"] or 0, "range": s["difficulty"] or 0,
                "state": "ready", "hasLyrics": bool(s["has_lyrics"]),
                "fraction": 1.0, "error": "", "source": "", "dir": s["dir"],
                "needsNet": cut_off and not ready_offline(s["id"]),
                "banner": s.get("banner_url") or self._banner_url(s["dir"]),
                "lyricsStatus": s.get("lyrics_status") or {},
                "lyricsJob": dict(self.prep.jobs.get(f"letra:{s['id']}", {})),
            })
        known = self._known_sources()
        q = self._query.strip().lower()
        for src in self.prep.pending_sources(known):
            if q and q not in src.stem.lower():
                continue
            j = self.prep.jobs.get(str(src), {})
            st = {"pending": "working", "running": "working", "failed": "error",
                  "done": "working"}.get(j.get("state"), "idle")
            out.append({
                "id": -1, "title": src.stem, "artist": "", "duration": 0, "range": 0,
                "state": st, "hasLyrics": False, "fraction": j.get("fraction", 0.0),
                "stage": j.get("stage", ""), "error": j.get("error", ""),
                "source": str(src), "dir": "", "banner": "", "needsNet": False,
            })
        return out

    @Property(bool, notify=settingsChanged)
    def canPrepare(self) -> bool:
        return self.server.can_prepare if self.server else prepmod.available()

    @Property("QVariantMap", notify=settingsChanged)
    def serverStatus(self) -> dict:
        if not self.server:
            return {"mode": "local", "online": False, "base": "", "error": ""}
        return {"mode": "servidor", "online": self.server.online, "base": self.server.base,
                "error": self.server.error, "pending": self.server.pending_notes()}

    @Property(str, constant=True)
    def inboxDir(self) -> str:
        return str(prepmod.INBOX)

    @Slot(str)
    def prepare(self, source: str) -> None:
        if self.server:
            self._bg(lambda: self.prep.submit(source), "Pedido de preparo enviado ao servidor")
            return
        if not prepmod.available():
            self.toast.emit("Preparar exige o ambiente do servidor nesta máquina")
            return
        self.prep.submit(Path(source))
        self.libraryChanged.emit()

    @Slot("QVariantList")
    def importFiles(self, urls: list) -> None:
        """Arquivos arrastados para a janela: copia para musicas/ e prepara.
        Com servidor: envia para o servidor, que prepara la."""
        if self.server:
            files = [Path(str(u).replace("file:///", "")) for u in urls]
            files = [p for p in files if p.suffix.lower() in prepmod.AUDIO_EXT and p.is_file()]
            if not files:
                self.toast.emit("Nenhum arquivo de áudio reconhecido")
                return

            def send():
                for p in files:
                    self._note.emit(f"Enviando {p.name} ao servidor")
                    self.server.upload(p)
            self._bg(send, f"{len(files)} arquivo(s) enviado(s); o servidor prepara")
            return
        n = 0
        prepmod.INBOX.mkdir(exist_ok=True)
        for u in urls:
            p = Path(str(u).replace("file:///", ""))
            if p.suffix.lower() not in prepmod.AUDIO_EXT or not p.is_file():
                continue
            dst = prepmod.INBOX / p.name
            if not dst.exists():
                shutil.copy2(p, dst)
            if prepmod.available():
                self.prep.submit(dst)
            n += 1
        self.toast.emit(f"{n} arquivo(s) de áudio recebido(s)" if n else
                        "Nenhum arquivo de áudio reconhecido")
        self.libraryChanged.emit()

    def _prefetch_next(self) -> None:
        """Modo servidor: baixa as proximas musicas da fila enquanto a atual
        toca, para a troca nao esperar download nem depender da internet."""
        if getattr(self, "_prefetching", False) or not self.server.online:
            return
        todo = list(dict.fromkeys(q["song_id"] for q in self.lib.queue()
                                  if q["state"] in ("waiting", "ready") and q["playable"]))[:PREFETCH_AHEAD]
        if not todo:
            return
        self._prefetching = True

        def run():
            try:
                for sid in todo:
                    s = self.lib.song(sid)
                    if s:
                        self.server.ensure_local(s["dir"])
            except (ServerError, OSError, ValueError, RuntimeError):
                pass                              # tenta de novo na hora de cantar
            finally:
                self._prefetching = False
        threading.Thread(target=run, daemon=True, name="pre-download").start()

    def _bg(self, fn, done_msg: str = "") -> None:
        """Roda fn fora da interface; erro de rede vira aviso, nao trava."""
        def run():
            try:
                fn()
                if done_msg:
                    self._note.emit(done_msg)
            except (ServerError, ValueError, OSError) as e:
                self._note.emit(str(e))
            self._ping.emit()
        threading.Thread(target=run, daemon=True).start()

    # ==== silabas em todas as musicas ===========================================

    @Property(bool, notify=sylChanged)
    def sylBusy(self) -> bool:
        return getattr(self, "_syl_busy", False)

    @Property(str, notify=sylChanged)
    def sylStatus(self) -> str:
        return getattr(self, "_syl_status", "")

    @staticmethod
    def _has_syl(s: dict) -> bool:
        return bool((s.get("lyrics_status") or {}).get("syllables"))

    @Slot()
    def syllablesAll(self) -> None:
        """Mede as silabas de todas as musicas com letra que ainda nao tem.
        Os pedidos entram numa fila (um por vez na placa de video, no
        servidor quando ha servidor); o botao mostra quantas ja ficaram
        prontas. Pode clicar de novo depois: o que ja tem silabas e pulado."""
        if self.sylBusy:
            return
        try:
            todo = [s for s in self.lib.songs() if s.get("dir") and s.get("has_lyrics") and not self._has_syl(s)]
        except (ServerError, OSError) as e:
            self.toast.emit(str(e))
            return
        if not todo:
            self.toast.emit("Todas as músicas com letra já passam sílaba por sílaba")
            return
        if not self.server and not prepmod.available():
            self.toast.emit("Esta máquina não tem o ambiente do servidor para medir as sílabas")
            return
        ids = {s["id"] for s in todo}
        self._syl_busy, self._syl_status = True, f"0 de {len(ids)}"
        self.sylChanged.emit()
        self.toast.emit(f"Medindo as sílabas de {len(ids)} música(s), uma por vez: uns 10 a 30 s cada")

        def run():
            import time
            try:
                for s in todo:
                    if self.server:
                        self.server.prep.redo_lyrics_remote(s["id"], None, None, True)
                    else:
                        self.prep.redo_lyrics(Path(s["dir"]), f"letra:{s['id']}", None, None, True)
                last, idle_since = -1, time.time()
                while True:
                    time.sleep(3)
                    inv = getattr(self.lib, "_invalidate", None)   # servidor: lista nova, sem cache
                    if inv:
                        inv()
                    songs = {s["id"]: s for s in self.lib.songs() if s["id"] in ids}
                    done = sum(self._has_syl(s) for s in songs.values())
                    failed = 0 if self.server else sum(
                        self.prep.jobs.get(f"letra:{i}", {}).get("state") == "failed" for i in ids)
                    if done != last:
                        last, idle_since = done, time.time()
                        self._syl_status = f"{done} de {len(ids)}"
                        self.sylChanged.emit()
                        self._ping.emit()
                    if done + failed >= len(ids):
                        break
                    if time.time() - idle_since > 300:   # nada andou em 5 min: para de acompanhar
                        failed = len(ids) - done
                        break
                msg = f"Sílabas prontas em {done} música(s)"
                self._note.emit(msg + (f"; {failed} não deram certo" if failed else ""))
            except (ServerError, OSError) as e:
                self._note.emit(f"Sílabas em todas: {e}"[:300])
            finally:
                self._syl_busy = False
                self.sylChanged.emit()
                self._ping.emit()

        threading.Thread(target=run, daemon=True, name="silabas-todas").start()

    # ==== preparar todas: tirar a demora da primeira vez =======================

    @Property(bool, notify=warmChanged)
    def warmBusy(self) -> bool:
        return getattr(self, "_warm_busy", False)

    @Property(str, notify=warmChanged)
    def warmStatus(self) -> str:
        return getattr(self, "_warm_status", "")

    @Slot()
    def prepareAll(self) -> None:
        """Deixa todas as musicas prontas para o primeiro play. No modo
        servidor baixa os arquivos de cada uma para o cache desta maquina (a
        maior demora); nos dois modos mede o volume que ainda nao foi medido.
        Pode clicar de novo: o que ja esta pronto e pulado. Roda numa thread."""
        if self.warmBusy:
            return
        try:
            songs = [s for s in self.lib.songs() if s.get("dir")]
        except (ServerError, OSError) as e:
            self.toast.emit(str(e))
            return
        self._warm_busy, self._warm_status = True, "Começando…"
        self.warmChanged.emit()

        def run():
            import soundfile as sf
            done = fail = 0
            for i, s in enumerate(songs):
                self._warm_status = f"{i + 1} de {len(songs)}"
                self.warmChanged.emit()
                try:
                    d = Path(s["dir"])
                    if self.server:
                        d = self.server.ensure_local(d)
                    if loudness.cached(d) is None and (d / "instrumental.wav").exists():
                        inst, sr = sf.read(str(d / "instrumental.wav"), dtype="float32", always_2d=True)
                        loudness.for_package(d, inst, sr)
                    done += 1
                except (ServerError, OSError, ValueError, RuntimeError):
                    fail += 1
            self._warm_busy = False
            self._warm_status = (f"{done} música(s) prontas" + (f", {fail} com erro (tente de novo)" if fail else ""))
            self.warmChanged.emit()
            self._note.emit(self._warm_status)
        threading.Thread(target=run, daemon=True, name="preparar-todas").start()

    @Slot()
    def rescan(self) -> None:
        if self.server:
            self._bg(lambda: self.lib.scan(), "Biblioteca do servidor atualizada")
            return
        n = self.lib.scan()
        self.toast.emit(f"{n} música(s) nova(s)" if n else "Biblioteca já estava em dia")
        self.libraryChanged.emit()

    # ==== letra: conferir e corrigir ==========================================

    @Slot(int, result="QVariantMap")
    def lyricsInfo(self, song_id: int) -> dict:
        """Texto atual (uma linha por linha) e o que falta, para o editor."""
        try:
            s = self.lib.song(song_id)
        except ServerError:
            self.toast.emit(OFFLINE_MSG)
            return {}
        if not s:
            return {}
        try:
            if self.server:
                data = self.server.lib.http.get(f"/api/songs/{song_id}/file/lyrics.json")
            else:
                data = json.loads((Path(s["dir"]) / "lyrics.json").read_text(encoding="utf-8"))
        except Exception:
            data = {}
        lines = data.get("lines") or []
        comp = (data.get("check") or {}).get("completeness") or {}
        return {
            "text": "\n".join(l["text"] for l in lines),
            "lines": len(lines),
            "transcribed": [{"t": l["start"], "text": l["text"]} for l in lines if l.get("origin") == "transcrita"],
            "gaps": comp.get("gaps_left") or [],
            "coverage": comp.get("coverage"),
            "source": (data.get("source") or {}).get("kind", ""),
            "sourceId": int((data.get("source") or {}).get("id") or 0),
            "sourceName": " - ".join(x for x in ((data.get("source") or {}).get("artist", ""),
                                                 (data.get("source") or {}).get("title", "")) if x),
            "measured": bool(comp),
            "syllables": bool(data.get("syllables")),
        }

    @Slot(int, str)
    @_offline_safe
    def fixLyrics(self, song_id: int, text: str) -> None:
        """text vazio: refaz pelo LRCLIB; senao usa a letra colada."""
        s = self.lib.song(song_id)
        if not s:
            return
        t = text.strip() or None
        if self.server:
            self._bg(lambda: self.server.prep.redo_lyrics_remote(song_id, t),
                     "Refazendo a letra no servidor")
            return
        if not prepmod.available():
            self.toast.emit("Esta máquina não tem o ambiente do servidor para sincronizar letra")
            return
        self.prep.redo_lyrics(Path(s["dir"]), f"letra:{song_id}", t)
        self.toast.emit("Refazendo a letra: leva de 30 s a 2 min")

    @Slot(int)
    @_offline_safe
    def syllablesFor(self, song_id: int) -> None:
        """Mede o tempo de cada silaba da letra pronta: o preenchimento da
        tela passa a andar silaba por silaba. Nao muda o texto nem o tempo
        das palavras."""
        s = self.lib.song(song_id)
        if not s or not s.get("has_lyrics"):
            self.toast.emit("Esta música não tem letra para dividir em sílabas")
            return
        if self.server:
            self._bg(lambda: self.server.prep.redo_lyrics_remote(song_id, None, None, True),
                     "Medindo as sílabas no servidor")
            return
        if not prepmod.available():
            self.toast.emit("Esta máquina não tem o ambiente do servidor para medir as sílabas")
            return
        self.prep.redo_lyrics(Path(s["dir"]), f"letra:{song_id}", None, None, True)
        self.toast.emit("Medindo as sílabas: leva uns 10 a 30 s")

    @Slot(int)
    def lyricsVersions(self, song_id: int) -> None:
        """Busca as letras que o LRCLIB tem para a musica (outra gravacao,
        ao vivo, outro cantor), com quanto cada uma bate com a voz. Responde
        em lyricsVersionsReady. Fica no servidor quando ha servidor."""
        try:
            s = self.lib.song(song_id)
        except ServerError:
            self.lyricsVersionsReady.emit(song_id, [], OFFLINE_MSG)
            return
        if not s:
            self.lyricsVersionsReady.emit(song_id, [], "música não encontrada")
            return
        if not self.server and not prepmod.available():
            self.lyricsVersionsReady.emit(song_id, [], "esta máquina não tem o ambiente do servidor para buscar letra")
            return

        def run() -> None:
            try:
                if self.server:
                    vs = self.server.prep.lyrics_versions_remote(song_id)
                else:
                    vs = self.prep.lyrics_versions(Path(s["dir"]))
                self.lyricsVersionsReady.emit(song_id, vs, "")
            except Exception as e:                     # rede, servidor ou subprocesso
                self.lyricsVersionsReady.emit(song_id, [], f"Não consegui buscar as versões: {e}"[:300])

        threading.Thread(target=run, daemon=True, name="versoes-letra").start()

    @Slot(int, int)
    @_offline_safe
    def useLyricsVersion(self, song_id: int, lrclib_id: int) -> None:
        """Refaz a letra com a versao do LRCLIB escolhida na lista."""
        s = self.lib.song(song_id)
        if not s or lrclib_id <= 0:
            return
        if self.server:
            self._bg(lambda: self.server.prep.redo_lyrics_remote(song_id, None, lrclib_id),
                     "Trocando a letra no servidor")
            return
        if not prepmod.available():
            self.toast.emit("Esta máquina não tem o ambiente do servidor para sincronizar letra")
            return
        self.prep.redo_lyrics(Path(s["dir"]), f"letra:{song_id}", None, lrclib_id)
        self.toast.emit("Trocando a letra: leva de 30 s a 2 min")

    # ==== remover musica (com PIN) ===========================================

    @Slot(int, str, result=str)
    def removeSong(self, song_id: int, pin: str) -> str:
        """Devolve "" se removeu, ou o motivo de nao ter removido."""
        ok, msg = self.pin.check(pin)
        if not ok:
            return msg
        try:
            s = self.lib.song(song_id)
            self.lib.trash_song(song_id, prepmod.INBOX)
        except (OSError, ValueError, ServerError) as e:
            return f"Não consegui remover: {e}"
        self.toast.emit(f"\"{s['title'] if s else 'Música'}\" foi para a lixeira ({TRASH})")
        self.libraryChanged.emit()
        return ""

    @Slot(int, str, str, str, result=str)
    def renameSong(self, song_id: int, title: str, artist: str, pin: str) -> str:
        """Renomeia com o PIN. Devolve "" se renomeou, ou o motivo."""
        ok, msg = self.pin.check(pin)
        if not ok:
            return msg
        try:
            r = self.lib.rename_song(song_id, title, artist)
        except (OSError, ValueError, ServerError) as e:
            return f"Não consegui renomear: {e}"
        self.toast.emit(f"Renomeada para \"{r['title']}\"")
        self.libraryChanged.emit()
        self.queueChanged.emit()
        self.rankingChanged.emit()
        return ""

    def _on_rank_reset(self, n: int) -> None:
        self.toast.emit(f"Ranking zerado pelo celular ({n} notas guardadas no histórico)")
        self.rankingChanged.emit()

    @Slot(str, result=str)
    def resetRanking(self, pin: str) -> str:
        """Zera o ranking com o PIN. Devolve "" se zerou, ou o motivo."""
        ok, msg = self.pin.check(pin)
        if not ok:
            return msg
        try:
            n = self.lib.reset_ranking()
        except (OSError, ValueError, ServerError) as e:
            return f"Não consegui zerar: {e}"
        self.toast.emit(f"Ranking zerado ({n} notas guardadas no histórico)")
        self.rankingChanged.emit()
        return ""

    @Slot(str, str, result=str)
    def changePin(self, old: str, new: str) -> str:
        ok, msg = self.pin.change(old, new)
        return "" if ok else msg

    # ==== capas (banner) =====================================================

    def _banner_url(self, d: str | None) -> str:
        if not d:
            return ""
        f = Path(d) / "banner.jpg"
        if not f.exists():
            return ""
        # ?v= troca quando a capa muda, para o QML nao usar a imagem em cache
        return QUrl.fromLocalFile(str(f)).toString() + f"?v={int(f.stat().st_mtime)}"

    @Slot(str, int, result=str)
    def bannerFor(self, d: str, _rev: int = 0) -> str:
        """_rev so serve para o QML reavaliar quando uma capa nova chega."""
        return self._banner_url(d)

    @Property(int, notify=bannerRevChanged)
    def bannerRev(self) -> int:
        return self._banner_rev

    @Property(str, notify=bannerRevChanged)
    def bannerStatus(self) -> str:
        return self._banner_status

    @staticmethod
    def _who(s: dict) -> tuple[str, str]:
        d = Path(s["dir"])
        try:
            meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        artist = meta.get("artist") or s.get("artist") or ""
        title = meta.get("title") or s.get("title") or ""
        if not artist and " - " in title:          # "Artista - Titulo.mp3"
            artist, title = (x.strip() for x in title.split(" - ", 1))
        return artist, title

    def _banner_pass(self, force: bool = False) -> None:
        """Busca a capa das musicas que estao sem. Roda fora da interface."""
        if self._offline or self.server or not self._banner_lock.acquire(blocking=False):
            return
        try:
            todo = [s for s in self.lib.songs() if s["dir"]
                    and covers.needs_banner(Path(s["dir"]), 0 if force else 24 * 3600)]
            found = 0
            for i, s in enumerate(todo):
                artist, title = self._who(s)
                self._banner_status = f"procurando capa {i + 1} de {len(todo)}: {title}"
                self._ping.emit()
                try:
                    src = covers.fetch_banner(Path(s["dir"]), artist, title)
                except Exception as e:  # rede fora, resposta estranha: segue para a proxima
                    src = None
                    self._banner_status = f"falhou em {title}: {e}"
                if src:
                    found += 1
                    with self.lib.lock:
                        self.lib.db.mark_song(s["id"], has_banner=1)
                    self._banner_rev += 1
            if todo:
                self._banner_status = (f"{found} capa(s) nova(s) de {len(todo)} música(s) sem capa"
                                       if found else "nenhuma capa nova encontrada")
            self._ping.emit()
        finally:
            self._banner_lock.release()

    def start_banner_pass(self, force: bool = False) -> None:
        threading.Thread(target=self._banner_pass, args=(force,), daemon=True,
                         name="banners").start()

    @Slot()
    def refreshCovers(self) -> None:
        if self.server:
            self._bg(self.server.refresh_covers)
        else:
            self.start_banner_pass(force=True)
        self.toast.emit("Procurando capas que faltam")

    # ==== busca e download na internet ========================================

    @Property("QVariantList", notify=remoteChanged)
    def remoteResults(self) -> list:
        out = []
        for r in self._remote:
            d = self._downloads.get(r["key"]) or (
                self.server.fetches.get(r["key"], {}) if self.server else {})
            st, frac, stage = d.get("state", ""), 0.0, d.get("error", "")
            if st == "preparing":
                j = self.prep.jobs.get(d.get("path", ""), {})
                frac, stage = j.get("fraction", 0.0), j.get("stage", "")
                if j.get("state") == "done":
                    st, stage = "ready", "na biblioteca"
                elif j.get("state") == "failed":
                    st, stage = "error", j.get("error", "falhou no preparo")
            elif st == "error":
                stage = plain.download(stage)
            out.append({**r, "state": st, "fraction": frac, "stage": stage})
        return out

    @Property(bool, notify=remoteChanged)
    def remoteBusy(self) -> bool:
        return self._remote_busy

    @Property(str, notify=remoteChanged)
    def remoteQuery(self) -> str:
        return self._remote_q

    @Property(str, notify=remoteChanged)
    def remoteNote(self) -> str:
        srcs = self.dl.sources()
        note = "Fontes: " + (", ".join(srcs) if srcs else "nenhuma")
        if "YouTube" not in srcs:
            note += ". YouTube entra quando o endereço da API for informado em Configurações > Músicas"
        if self._remote_errors and self._remote:
            note += ". Avisos: " + " ".join(self._remote_errors).rstrip(".")
        return note

    @Property(str, notify=remoteChanged)
    def remoteError(self) -> str:
        """Por que a busca nao trouxe nada, quando a culpa nao e do nome digitado."""
        return "" if self._remote else " ".join(self._remote_errors)

    @Slot(str)
    def remoteSearch(self, q: str) -> None:
        q = q.strip()
        if not q or self._remote_busy:
            return
        self._remote_q, self._remote_busy, self._remote_errors = q, True, []
        self.remoteChanged.emit()

        def work():
            try:
                res, errs = self.dl.search(q)
            except Exception as e:
                res, errs = [], [str(e)]
            self._remote, self._remote_errors, self._remote_busy = res, plain.search(errs), False
            self._ping.emit()
        threading.Thread(target=work, daemon=True, name="busca").start()

    @Slot(str)
    def download(self, key: str) -> None:
        if self._downloads.get(key, {}).get("state") in ("downloading", "preparing", "ready"):
            return
        if self.server:
            self._bg(lambda: self.server.fetch(key))
            return
        self._downloads[key] = {"state": "downloading", "error": "baixando"}
        self.remoteChanged.emit()

        def work():
            try:
                path, _artist, _title = self.dl.download(key)
            except Exception as e:
                self._downloads[key] = {"state": "error", "error": str(e)[:200]}
                self._ping.emit()
                return
            if prepmod.available():
                self._downloads[key] = {"state": "preparing", "path": str(path), "error": ""}
                self.prep.submit(path)
            else:
                self._downloads[key] = {"state": "downloaded", "path": str(path),
                                        "error": "baixada em musicas/, falta preparar"}
            self._ping.emit()
        threading.Thread(target=work, daemon=True, name="download").start()

    def _guest_deliver(self, path: Path) -> None:
        """Arquivo baixado pelo celular: prepara aqui ou manda ao servidor."""
        if self.server:
            stored = self.server.upload(path)          # o servidor prepara ao receber
            same = False
            try:
                same = bool(stored) and Path(stored).resolve() == path.resolve()
            except OSError:
                pass
            if not same:            # app e servidor na mesma maquina: o arquivo e o do servidor
                try:
                    path.unlink()
                    path.with_name(path.name + ".source.json").unlink(missing_ok=True)
                except OSError:
                    pass
        elif prepmod.available():
            self.prep.submit(path)
        else:
            raise RuntimeError("preparo indisponível neste computador")
        self.toast.emit(f"Convidado baixou \"{path.stem}\": preparando")

    def _guest_ready(self, stem: str) -> bool:
        """A musica baixada pelo celular ja esta na biblioteca? O nome da
        musica nasce do nome do arquivo ("Artista - Titulo")."""
        want = stem.strip().lower()
        for s in self.lib.songs(stem.split(" - ")[-1]):
            names = {(s["title"] or "").lower(), f"{s['artist'] or ''} - {s['title'] or ''}".lower()}
            if want in names:
                return True
        return False

    @Property(bool, notify=settingsChanged)
    def guestDownloads(self) -> bool:
        return self.guest_fetch.enabled

    @Slot(bool)
    def setGuestDownloads(self, on: bool) -> None:
        self.guest_fetch.enabled = bool(on)
        self._store.set_last(guest_downloads=bool(on))
        self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def jamendoId(self) -> str:
        return self._store.last("jamendo", "") or ""

    @Slot(str)
    def setJamendoId(self, v: str) -> None:
        v = v.strip()
        self._store.set_last(jamendo=v)
        self.dl.set_jamendo(v)
        self.guest_fetch.dl.set_jamendo(v)
        self.settingsChanged.emit()
        self.remoteChanged.emit()

    @Property(str, notify=settingsChanged)
    def youtubeApi(self) -> str:
        # Unica fonte de busca: sem nada salvo, assume a API na porta 8090.
        return self._store.last("youtube_api", None) or DEFAULT_YOUTUBE_API

    @Slot(str)
    def setYoutubeApi(self, v: str) -> None:
        v = v.strip().rstrip("/")
        if v and not v.lower().startswith(("http://", "https://")):
            v = "http://" + v          # "localhost:8090" colado sem esquema
        self._store.set_last(youtube_api=v)
        self.dl.set_youtube(v)
        self.guest_fetch.dl.set_youtube(v or DEFAULT_YOUTUBE_API)
        self.settingsChanged.emit()
        self.remoteChanged.emit()

    # ==== papel de parede durante a musica ===================================

    # ---- som do fim da musica (engine/sfx.py) ------------------------------

    @Property(bool, notify=settingsChanged)
    def endSound(self) -> bool:
        return bool(self._store.last("end_sound", True))

    @Slot(bool)
    def setEndSound(self, on: bool) -> None:
        self._store.set_last(end_sound=bool(on))
        self.settingsChanged.emit()

    @Property(int, constant=True)
    def endRollMs(self) -> int:
        """Duracao do rufar: a nota conta na tela nesse tempo e trava no prato."""
        from engine import sfx
        return int(sfx.ROLL_S * 1000)

    @Slot(float, result=str)
    def endSoundFor(self, total: float) -> str:
        """URL da vinheta da faixa da nota (gerada na primeira vez)."""
        from engine import sfx
        try:
            files = sfx.ensure(CLIENT_DIR / "data" / "sfx")
        except OSError:
            return ""
        return QUrl.fromLocalFile(str(files[sfx.band(total)])).toString()

    def _wall(self) -> dict:
        return {"enabled": True, "opacity": 0.3, **(self._store.last("wallpaper", {}) or {})}

    @Property(bool, notify=settingsChanged)
    def wallpaperEnabled(self) -> bool:
        return bool(self._wall()["enabled"])

    @Property(float, notify=settingsChanged)
    def wallpaperOpacity(self) -> float:
        return float(self._wall()["opacity"])

    @Slot(bool, float)
    def setWallpaper(self, enabled: bool, opacity: float) -> None:
        self._store.set_last(wallpaper={"enabled": bool(enabled),
                                        "opacity": round(max(0.0, min(1.0, opacity)), 2)})
        self.settingsChanged.emit()

    # ==== previa na biblioteca e forma de exibir ============================

    def _lib_ui(self) -> dict:
        return {"preview": True, "volume": 0.5, "view": "grid", "order": SONG_ORDERS[0],
                **(self._store.last("library_ui", {}) or {})}

    def _set_lib_ui(self, **kw) -> None:
        self._store.set_last(library_ui={**self._lib_ui(), **kw})
        self.settingsChanged.emit()

    @Property(bool, notify=settingsChanged)
    def previewEnabled(self) -> bool:
        return bool(self._lib_ui()["preview"])

    @Property(float, notify=settingsChanged)
    def previewVolume(self) -> float:
        return float(self._lib_ui()["volume"])

    @Property(str, notify=settingsChanged)
    def libraryView(self) -> str:
        return str(self._lib_ui()["view"])

    @Slot(bool)
    def setPreviewEnabled(self, on: bool) -> None:
        self._set_lib_ui(preview=bool(on))

    @Slot(float)
    def setPreviewVolume(self, v: float) -> None:
        self._set_lib_ui(volume=round(max(0.0, min(1.0, v)), 2))

    @Slot(str)
    def setLibraryView(self, v: str) -> None:
        self._set_lib_ui(view="list" if v == "list" else "grid")

    @Property(str, notify=settingsChanged)
    def libraryOrder(self) -> str:
        o = str(self._lib_ui()["order"])
        return o if o in SONG_ORDERS else SONG_ORDERS[0]

    @Slot(str)
    def setLibraryOrder(self, o: str) -> None:
        if o in SONG_ORDERS and o != self.libraryOrder:
            self._set_lib_ui(order=o)
            self.libraryChanged.emit()

    @Slot(int, str, result="QVariantMap")
    def previewSources(self, song_id: int, d: str) -> dict:
        """Instrumental e voz da musica, tocados juntos = a musica original.
        No modo servidor, se ainda nao estao no cache, tocam direto do desktop
        (comprimidas, pelo Tailscale)."""
        out = {"gain": 1.0}
        if d:   # volume nivelado, se a musica ja foi medida (tocou uma vez ou preparada agora)
            m = loudness.cached(Path(d))
            if m:
                out["gain"] = loudness.gain_from(m)
        for key, name in (("inst", "instrumental.wav"), ("voc", "vocals.wav")):
            p = Path(d) / name if d else None
            if p is not None and p.exists():
                out[key] = QUrl.fromLocalFile(str(p)).toString()
            elif self.server and song_id >= 0:
                out[key] = (f"{self.server.base}/api/songs/{song_id}/file/{name}"
                            + ("?fmt=ogg" if self.server.can_ogg else "?flac=1"))
            else:
                out[key] = ""
        return out

    # ==== cantar =============================================================

    def _still_scoring(self) -> bool:
        """Entre o fim da musica e a nota (cerca de 1 s): chamar outra musica
        aqui jogaria fora a nota de quem acabou de cantar."""
        if self._perform.state != "finishing":
            return False
        self.toast.emit("Calculando a nota de quem acabou de cantar. Tente de novo em seguida")
        return True

    def _second_touch(self) -> bool:
        """Dois toques seguidos em chamar pulavam uma pessoa (festa de teste, 23/12/2026)."""
        st = self._perform.state
        if time.monotonic() - self._state_at >= SECOND_TOUCH_S.get(st, 0.0):
            return False
        if st != "error":
            self.toast.emit(f"Já chamei: é a vez de {self._on_mic() or 'quem pediu'}")
        return True

    def _on_mic(self) -> str:
        p = self._perform
        return "" if p.singer in ("", "Você") else names({"singer": p.singer, "partner": p.singer2})

    def cut_question(self, cut=None) -> dict:
        """A pergunta antes de cortar quem esta cantando, ou {} se nao ha musica tocando
        nem em pausa. cut: a musica que a pessoa ja aceitou parar (perform.take); se
        outra comecou enquanto a pergunta esperava, pergunta de novo."""
        p = self._perform
        if p.state not in ("playing", "paused") or cut == p.take:
            return {}
        who = self._on_mic()
        return {"id": p.take, "title": f"Parar a música de {who}?" if who else "Parar a música?",
                "text": (f"\"{p.title}\" ainda não acabou" if p.title else "A música ainda não acabou")
                + ". Chamando outra pessoa agora, esta vez fica sem nota. Para guardar a nota, use antes "
                  "\"Encerrar e ver nota\"."}

    def _asks_first(self, cut, *what) -> bool:
        q = self.cut_question(cut)
        if q:
            self._asked = (q["id"], *what)
            self.askCut.emit(q)
        return bool(q)

    @Slot()
    @_offline_safe
    def cutNow(self) -> None:
        """Resposta "Parar e chamar" da pergunta na TV."""
        asked, self._asked = self._asked, ()
        if asked:
            cut, what, *arg = asked
            what(*arg, cut=cut)

    def _give_back(self, first: bool) -> None:
        """Outra pessoa vai cantar. Quem foi chamado e ainda nao comecou volta para a
        fila, logo depois de quem entra (first: ja como proxima). Antes ia para "ja
        cantou" e perdia a vez. Quem foi cortado no meio, com a pergunta, sai."""
        item, self._current_item = self._current_item, None
        if not item or item.get("id") is None:
            return
        i = item["id"]
        if self._perform.state not in ("loading", "ready"):
            self._party_write(lambda: self.lib.set_queue_state(i, "done"))
            return

        def back() -> None:
            self.lib.requeue(i)
            if first:
                self.lib.move(i, 0)
        self._party_write(back)
        self.toast.emit(f"O pedido de {names(item)} voltou para a fila, logo em seguida")

    def _keep_turn(self, item: dict | None) -> None:
        """Anota neste computador o pedido que esta na vez, para _resume_turn."""
        v = {"id": item["id"], "singer": item.get("singer") or "", "song_id": item.get("song_id"),
             "party": self.sessionCode} if item and item.get("id") is not None else {}
        if v != (self._store.last("on_stage", {}) or {}):
            try:
                self._store.set_last(on_stage=v)
            except OSError:
                pass                    # disco cheio nao pode impedir ninguem de cantar

    def _resume_turn(self) -> None:
        """O app fechou com alguem na vez: a pessoa volta para a frente da fila. Antes
        ficava em "cantando agora", sem musica e sem botao, e na proxima chamada ia
        para quem ja cantou, sem nota (festa de teste, 23/12/2026). So o pedido que
        este computador chamou: no modo servidor pode haver outra TV na mesma festa."""
        was, self._on_stage = self._on_stage, {}
        if not was or self._current_item is not None:
            return
        self._keep_turn(None)
        now = self._party()["now"]
        if not now or was.get("party") != self.sessionCode or not (
                now["id"] == was.get("id")          # pedido feito sem conexao muda de numero
                or (now["singer"], now["song_id"]) == (was.get("singer"), was.get("song_id"))):
            return

        def back() -> None:
            self.lib.requeue(now["id"])
            self.lib.move(now["id"], 0)
        self._party_write(back)
        # na abertura a tela ainda nao existe: o aviso espera por ela
        QTimer.singleShot(1500, lambda: self.toast.emit(
            f"O app fechou na vez de {names(now)}: o pedido voltou para a frente da fila"))

    def _load_for(self, song: dict, singer: str, item: dict | None, partner: str = "") -> None:
        self._current_item = item
        self._keep_turn(item)
        self._perform.setSinger(singer or "Você")
        self._perform.setSinger2(partner or "")
        self._perform.loadFrom(song["dir"])
        self.navigate.emit("perform")

    @Slot(int)
    @_offline_safe
    def singNow(self, song_id: int) -> None:
        self._sing(song_id, self._singer, "")

    @Slot(int, str, str)
    @_offline_safe
    def sing(self, song_id: int, singer: str, partner: str) -> None:
        """Cantar agora, solo (partner vazio) ou em dupla."""
        self._sing(song_id, singer, partner)

    def _sing(self, song_id: int, singer: str, partner: str, cut=None) -> None:
        if self._still_scoring():
            return
        s = self.lib.song(song_id)
        if not s or self._asks_first(cut, self._sing, song_id, singer, partner):
            return
        singer = " ".join((singer or self._singer).split())[:40]
        partner = " ".join((partner or "").split())[:40]
        if singer:
            self.setSinger(singer)
        self._give_back(first=True)
        self._load_for(s, singer, None, partner)

    @Slot(int, str, str)
    @_offline_safe
    def enqueueWith(self, song_id: int, singer: str, partner: str) -> None:
        try:
            self.lib.enqueue(singer or self._singer, song_id, "notebook", partner or "")
        except ValueError as e:
            self.toast.emit(str(e))
            return
        self.toast.emit(f"Na fila, posição {sum(q['state'] != 'singing' for q in self.lib.queue())}")

    @Slot(int, str)
    @_offline_safe
    def enqueue(self, song_id: int, singer: str) -> None:
        try:
            r = self.lib.enqueue(singer or self._singer, song_id)
        except ValueError as e:
            self.toast.emit(str(e))
            return
        self.toast.emit(f"Na fila, posição {sum(q['state'] != 'singing' for q in self.lib.queue())}")
        _ = r

    # ==== fila ===============================================================

    def _qitem(self, q: dict) -> dict:
        return {"id": q["id"], "singer": q["singer"] or "?", "color": q["color"] or "#FF2D95",
                "partner": q.get("partner") or "", "partnerColor": q.get("partner_color") or "#00E5FF",
                "title": q["title"], "artist": q["artist"] or "", "state": q["state"],
                "playable": bool(q["playable"]), "hasLyrics": bool(q["has_lyrics"]),
                "guest": q["requested_by"] == "convidado",
                "photo": self.photoUrl(q["singer"] or ""), "partnerPhoto": self.photoUrl(q.get("partner") or "")}

    def _party(self) -> dict:
        try:
            return self.lib.party_queue()
        except (ServerError, OSError):
            return {"now": None, "next": [], "done": []}

    @Property("QVariantList", notify=queueChanged)
    def queue(self) -> list:
        """So quem ainda vai cantar, na ordem."""
        return [self._qitem(q) for q in self._party()["next"]]

    @Property("QVariantMap", notify=queueChanged)
    def nowSinging(self) -> dict:
        now = self._party()["now"]
        return self._qitem(now) if now else {}

    @Property("QVariantList", notify=queueChanged)
    def queueHistory(self) -> list:
        """Quem ja cantou nesta festa, mais recente primeiro."""
        return [self._qitem(q) for q in self._party()["done"]]

    @Slot()
    @_offline_safe
    def clearQueueHistory(self) -> None:
        n = self.lib.clear_history()
        self.queueChanged.emit()
        self.toast.emit("Histórico da fila limpo" if n else "O histórico já estava vazio")

    # ==== controle remoto pelo celular (so com PIN) ============================

    @Slot()
    def escapeKey(self) -> None:
        """Tecla Esc na janela (fecha a janela aberta por cima), pelo controle."""
        from PySide6.QtCore import QCoreApplication, QEvent, Qt
        from PySide6.QtGui import QGuiApplication, QKeyEvent
        w = QGuiApplication.focusWindow() or (QGuiApplication.topLevelWindows() or [None])[0]
        if w is None:
            return
        for typ in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            QCoreApplication.sendEvent(w, QKeyEvent(typ, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))

    @Slot(str)
    def reportScreen(self, key: str) -> None:
        """A janela avisa a tela atual (para o celular mostrar onde a TV esta)."""
        self._screen = key

    def _same_touch(self, *what) -> bool:
        """O mesmo pedido do celular outra vez em 2 s: toque duplo."""
        last, at = self._last_touch
        if last == what and time.monotonic() - at < 2.0:
            return True
        self._last_touch = (what, time.monotonic())
        return False

    def _on_remote(self, cmd: str, arg_json: str) -> None:
        """Na thread da interface. Musica e fila ficam aqui; tela, setas e o
        que mexe na execucao vao para o QML (Main.qml, onRemoteCommand)."""
        try:
            arg = json.loads(arg_json) if arg_json else {}
        except ValueError:
            arg = {}
        name = " ".join(str(arg.get("name", "")).split())[:40]
        partner = " ".join(str(arg.get("partner", "")).split())[:40]
        try:
            sid = int(arg.get("song_id") or 0)
        except (TypeError, ValueError):
            sid = 0
        if cmd in ("sing", "queue") and self._same_touch(cmd, sid, name, partner):
            return
        cut = arg.get("force")             # a musica que a pessoa aceitou parar, la no celular
        if cmd == "sing" and sid:
            self._remote_call(cut, self._sing, sid, name or self._singer, partner)
        elif cmd == "queue" and sid:
            self.enqueueWith(sid, name or self._singer, partner)
            self.toast.emit(f"{name or self._singer} entrou na fila")
        elif cmd == "next":
            self._remote_call(cut, self._call_next)
        elif cmd == "mix":
            self._remote_mix(arg)
        else:
            self.remoteCommand.emit(cmd, arg)

    @_offline_safe
    def _remote_call(self, cut, what, *arg) -> None:
        what(*arg, cut=cut)

    # Barras de mic e audio que a aba "Mixagem" do celular mexe: as mesmas
    # dos Ajustes da TV, com os mesmos limites. nome -> (minimo, maximo)
    MIX_RANGES = {"music": (0.0, 1.0), "guide": (0.0, 1.0), "preview": (0.0, 1.0),
                  "monitor": (0.0, 2.0), "echo": (0.0, 1.0), "tune": (0.0, 1.0),
                  "gate": (-70.0, -20.0), "latency": (-150.0, 150.0)}
    MIX_SWITCHES = {"monitorOn", "boostOn", "previewOn"}

    def _remote_mix(self, arg: dict) -> None:
        """Na thread da interface: aplica uma barra ou chave da Mixagem."""
        name = str(arg.get("name", ""))
        p = self._perform
        if name in self.MIX_SWITCHES:
            on = bool(arg.get("value"))
            if name == "monitorOn":
                p.setMonitorOn(on)
            elif name == "boostOn":
                p.setBoostOn(on)
            else:
                self.setPreviewEnabled(on)
            return
        if name not in self.MIX_RANGES:
            return
        try:
            v = float(arg.get("value"))
        except (TypeError, ValueError):
            return
        if v != v:                                   # NaN
            return
        lo, hi = self.MIX_RANGES[name]
        v = max(lo, min(hi, v))
        if name == "music":
            self.setMix(v, self.guideVolume)
        elif name == "guide":
            self.setMix(self.instrumentalVolume, v)
        elif name == "preview":
            self.setPreviewVolume(v)
        elif name == "monitor":
            if not p.monitorOn:                      # como na TV: mexer na barra ja liga
                p.setMonitorOn(True)
            p.setMonitorVolume(v)
        elif name == "echo":
            p.setEchoAmount(v)
        elif name == "tune":
            p.setTuneAmount(v)
        elif name == "gate":
            self._audio.setGate(10 ** (v / 20))
        elif name == "latency":
            self._audio.setLatencyOffset(round(v / 5) * 5)

    def _mix_state(self) -> dict:
        p, a = self._perform, self._audio
        gate = float(a.rmsGate)
        return {"music": round(self.instrumentalVolume, 2), "guide": round(self.guideVolume, 2),
                "preview": round(self.previewVolume, 2), "previewOn": bool(self.previewEnabled),
                "monitorOn": bool(p.monitorOn), "monitor": round(p.monitorVolume, 2),
                "boostOn": bool(p.boostOn), "echo": round(p.echoAmount, 2), "tune": round(p.tuneAmount, 2),
                "gate": round(20 * math.log10(gate), 1) if gate > 0 else -70.0,
                "latency": round(a.latencyOffsetMs, 1), "latencyTotal": round(a.totalLatencyMs, 0)}

    def _remote_state(self) -> dict:
        p = self._perform
        why = p.error or (f"O som parou. {p.soundLost}" if p.soundLost else "")
        st = {"screen": self._screen, "state": p.state, "error": why, "title": p.title, "artist": p.artist,
              "singer": p.singer, "time": round(p.time, 1), "duration": round(p.duration, 1),
              "key": p.key, "keyMax": p.keyMax, "next": None}
        try:
            st["mix"] = self._mix_state()
        except Exception:                            # audio ainda abrindo: o resto do estado vale
            st["mix"] = None
        try:
            q = self.lib.next_item()
            if q:
                st["next"] = {"singer": q.get("singer") or "", "partner": q.get("partner") or "",
                              "title": q.get("title") or ""}
        except (ServerError, OSError):
            pass
        return st

    def _announce_queued(self, item_id: int) -> None:
        """Monta o aviso "entrou na fila" com foto e lugar na espera."""
        p = self._party()
        for i, q in enumerate(p["next"]):
            if q["id"] == item_id:
                info = self._qitem(q)
                info["place"] = i + 1
                self.guestQueued.emit(info)
                return

    # ==== fotos dos convidados ==============================================

    @Slot(str, result=str)
    def photoUrl(self, name: str) -> str:
        """file:/// da foto da pessoa, ou "" se nao tem. O ?r= forca recarga."""
        p = self.photos.path(name)
        return QUrl.fromLocalFile(str(p)).toString() + f"?r={self.photos.rev}" if p else ""

    @Property(int, notify=settingsChanged)
    def photoCount(self) -> int:
        return self.photos.count()

    @Slot()
    def clearPhotos(self) -> None:
        n = self.photos.clear()
        self.toast.emit(f"{n} foto(s) apagada(s)")

    @Slot(int, int)
    @_offline_safe
    def moveItem(self, item_id: int, to_index: int) -> None:
        self.lib.move(item_id, to_index)

    @Slot(int)
    @_offline_safe
    def removeItem(self, item_id: int) -> None:
        self.lib.remove(item_id)

    @Slot(int)
    @_offline_safe
    def passTurn(self, item_id: int) -> None:
        """Quem esta em PROXIMO saiu da sala: quem vem depois passa na frente, e a
        pessoa fica logo atras. Antes so dava para chamar, e ela perdia o lugar."""
        me = next((q for q in self.lib.queue() if q["id"] == item_id), None)
        other = next((q for q in self.lib.callables() if q["id"] != item_id), None)
        if me is None or other is None:
            self.toast.emit("Ninguém mais pode cantar agora: as outras músicas ainda não estão prontas")
            return
        self.lib.move(other["id"], 0)
        self.toast.emit(f"A vez de {names(me)} passou para {names(other)}")

    @Slot()
    @_offline_safe
    def startNext(self) -> None:
        self._call_next()

    def _call_next(self, cut=None) -> None:
        if self._still_scoring() or self._second_touch():
            return
        q = self.lib.next_item()
        if q is None:
            waiting = any(x["state"] in ("waiting", "ready") for x in self.lib.queue())
            self.toast.emit("Sem internet: as músicas da fila ainda não foram baixadas neste computador"
                            if waiting and self.server and not self.server.online
                            else "A próxima música ainda está sendo preparada" if waiting else "A fila está vazia")
            return
        if self._asks_first(cut, self._call_next):
            return
        song = self.lib.song(q["song_id"])
        self._give_back(first=False)
        self._party_write(lambda: self.lib.start_singing(item_id=q["id"]))
        self._load_for(song, q["singer"] or "", q, q.get("partner") or "")

    @Slot()
    def refreshDevices(self) -> None:
        """Microfone ou fone plugado com o app aberto. Reiniciar o audio derruba
        qualquer musica aberta, entao so entre as musicas."""
        if self._perform.state in ("loading", "playing", "paused", "finishing"):
            self.toast.emit("Termine a música antes de procurar aparelhos")
            return
        again = self._perform.state == "ready"      # musica carregada, sem tocar: volta sozinha
        self._perform.release()
        try:
            self.toast.emit(self._audio.rescan())
        except Exception as e:                      # driver que nao reinicia
            self.toast.emit(plain.sound(e))
        if again:
            self._perform.restart()

    @Slot()
    @_offline_safe
    def newSession(self) -> None:
        self.lib.new_session()
        self.settingsChanged.emit()
        self.toast.emit("Festa nova: código trocado, fila e ranking da sessão zerados")

    @Property(str, notify=settingsChanged)
    def sessionCode(self) -> str:
        return self.lib.session["token"]

    @Property("QVariantMap", notify=settingsChanged)
    def party(self) -> dict:
        """Quando a festa aberta comecou. O app reabre sempre na ultima; semanas
        depois, "Esta festa" misturava a de hoje com a antiga (a de 11/12/2026
        seguia aberta em 22/12). old: hora de perguntar se e outra."""
        t = float(self.lib.session.get("created_at") or 0)
        if not t:
            return {"since": "", "old": False}
        return {"since": time.strftime("%d/%m/%Y", time.localtime(t)),
                "old": time.time() - t > PARTY_OLD_S and self.lib.party_used()}

    @Property("QVariantMap", notify=settingsChanged)
    def network(self) -> dict:
        addrs = local_addresses()
        host = addrs.get("lan") or addrs.get("tailscale") or "127.0.0.1"
        port = self.guest.port
        url = f"http://{host}:{port}/?s={self.sessionCode}"
        return {"lan": addrs.get("lan", ""), "tailscale": addrs.get("tailscale", ""),
                "port": port, "url": url, "short": f"{host}:{port}",
                "running": self.guest.running, "error": self.guest.error}

    # ==== resultado ==========================================================

    def _party_write(self, fn, then=None) -> None:
        """Grava na festa (fila, nota) e entrega o resultado a then(valor ou erro).

        Modo local: na hora, o banco responde em milissegundos. Modo servidor:
        por tras e em ordem. Feito na interface, uma queda de internet no fim da
        musica deixava a tela parada e a nota se perdia (22/12/2026)."""
        def attempt():
            try:
                return fn()
            except Exception as e:          # a tela segue; quem espera o valor decide
                return e
        if self._writer is None:
            self._on_written((then, attempt()))
        else:
            self._writer.submit(lambda: self._written.emit((then, attempt())))

    def _on_written(self, payload) -> None:
        then, value = payload
        if then:
            then(value)
        self.queueChanged.emit()

    def _did_not_open(self, item: dict) -> None:
        """A musica nem abriu (sem internet, microfone fora, arquivo ruim): a pessoa
        continua na fila, mas sai da frente de quem ainda nao tentou. Voltando so uma
        posicao, dois pedidos que nao abrem se revezavam na frente e a terceira
        pessoa nunca era chamada (festa de teste, 23/12/2026)."""
        i = item["id"]
        n = self._failed[i] = self._failed.get(i, 0) + 1
        failed, others = set(self._failed), bool(self._party()["next"])

        def back() -> None:
            self.lib.requeue(i)
            if n > 1:
                self.lib.move(i, 9999)
            up = self.lib.callables()
            ok = next((q["id"] for q in up if q["id"] not in failed), None)
            if ok is not None and up[0]["id"] in failed:
                self.lib.move(ok, 0)
        self._party_write(back)
        self.toast.emit(f"A música não abriu de novo. O pedido de {names(item)} foi para o fim da fila" if n > 1 and others
                        else f"A música não abriu. O pedido de {names(item)} continua na fila")

    def _on_perform_state(self) -> None:
        st, before = self._perform.state, self._perf_state
        self._perf_state = st
        # erro no fim da musica nao veio de uma chamada: nada a segurar
        self._state_at = time.monotonic() if st != "error" or before == "loading" else 0.0
        d = Path(self._perform.packageDir)
        if st == "playing" and self._current_item:
            self._failed.pop(self._current_item.get("id"), None)      # abriu: nada contra este pedido
        if st == "playing" and self._current_item is None and not self._demo:
            # cantar agora pela biblioteca (ou cantar de novo): entra na fila
            # da festa como "cantando agora". O item ganha o "id" quando a fila responder
            item = self._current_item = {}
            who, who2 = self._perform.singer, self._perform.singer2

            def begin() -> None:
                song = self.lib.song_by_dir(d)
                if song:
                    item.update(self.lib.start_singing(who, song["id"], who2) or {},
                                singer=who, partner=who2, song_id=song["id"])
            self._party_write(begin, lambda _: self._keep_turn(item) if self._current_item is item else None)
            return
        if st not in ("error", "finished"):
            return
        item, self._current_item = self._current_item, None
        self._keep_turn(None)

        def leave_queue() -> None:
            if item and item.get("id") is not None:
                self.lib.set_queue_state(item["id"], "done")
        if st == "error":
            if item is None:
                return
            if before in ("playing", "paused", "finishing"):
                # musica encerrada sem nota (ex.: parou logo no inicio): libera a
                # fila, senao o item fica "cantando agora" para sempre
                self._party_write(leave_queue)
            elif item.get("id") is not None:
                self._did_not_open(item)             # ninguem perde a vez
            return

        r = dict(self._perform.result)
        duet = r.pop("duet", None)
        singer, singer2 = self._perform.singer, (duet or {}).get("singer2", "")
        shown = {"singer": singer, "demo": self._demo, "title": self._perform.title,
                 "artist": self._perform.artist, "photo": self.photoUrl(singer or "")}
        if duet:
            # cada pessoa entra no ranking com a propria nota; a soma e da dupla
            r2 = duet["r2"]
            shown["duet"] = {"singer2": singer2, "total2": r2.get("total", 0), "sum": duet["sum"],
                             "silent2": bool(r2.get("silent")),
                             "speaker2": bool(r2.get("heard_speaker")), "crosstalk": duet.get("crosstalk", {}),
                             "dims2": {k: r2.get(k, 0) for k in ("pitch", "timing", "stability", "dynamics", "coverage")},
                             "photo2": self.photoUrl(singer2 or "")}
        self._result = {**r, **shown}
        self._result_info = {"saved": False, "pending": False, "error": "",
                             "bestBefore": -1.0, "rank": 0, "rankOf": 0, "rank2": 0}

        def keep() -> dict:
            out = dict(self._result_info)
            # dupla com um microfone mudo: so entra no ranking quem foi ouvido
            people = [(singer, r, "rank")] + ([(singer2, duet["r2"], "rank2")] if duet and singer2 else [])
            people = [p for p in people if not p[1].get("silent")]
            pid = 0
            try:
                song = self.lib.song_by_dir(d) if singer and not self._demo else None
                if song:
                    pids = [self.lib.save_performance(song["id"], who, x) for who, x, _ in people]
                    pid = pids[0]
                    out.update(saved=True, pending=pid == 0)     # 0: esperando a conexao
            finally:
                leave_queue()                                # nem erro na nota trava a fila
            if song and pid:
                try:
                    bb = self.lib.best_before(song["id"], people[0][0], pid)
                    out["bestBefore"] = -1.0 if bb is None else bb
                    # festa com mais de um nivel: o lugar e entre quem cantou no mesmo
                    lvl = r.get("difficulty") if len(self.lib.levels_sung(True)) > 1 else None
                    out["level"] = DIFFICULTY_LABEL.get(lvl, "")
                    for who, _, place in people:
                        out[place], out["rankOf"] = self.lib.rank_of(who, True, lvl)
                except ServerError:
                    out["error"] = "sem conexão para ver o ranking agora"
            return out

        def kept(value) -> None:
            if isinstance(value, Exception):
                self._result_info = {**self._result_info, "error": f"não consegui gravar a nota: {value}"}
            else:
                self._result_info = value
            self.resultInfoChanged.emit()
            self.rankingChanged.emit()
        self._party_write(keep, kept)
        self.resultChanged.emit()
        self.resultInfoChanged.emit()
        self.navigate.emit("result")

    @Property("QVariantMap", notify=resultChanged)
    def result(self) -> dict:
        return self._result

    @Property("QVariantMap", notify=resultInfoChanged)
    def resultInfo(self) -> dict:
        """O que so se sabe depois de gravar: recorde e lugar no ranking. No modo
        servidor chega um instante depois da nota."""
        return self._result_info

    @Property(bool, notify=queueChanged)
    def hasNext(self) -> bool:
        return self.lib.next_item() is not None

    @Property(bool, notify=queueChanged)
    def otherNext(self) -> bool:
        """Ha alguem para chamar alem de quem acabou de dar erro?"""
        try:
            q = self.lib.next_item()
        except ServerError:
            q = None
        return bool(q and q["id"] not in self._failed)

    @Property("QVariantMap", notify=queueChanged)
    def nextUp(self) -> dict:
        """Quem vem a seguir na fila, para o canto da tela durante a musica."""
        try:
            q = self.lib.next_item()
        except ServerError:
            q = None
        if not q:
            return {}
        return {"singer": q.get("singer") or "", "partner": q.get("partner") or "",
                "title": q.get("title") or "", "color": q.get("color") or ""}

    @Slot()
    def singAgain(self) -> None:
        self._perform.restart()
        self.navigate.emit("perform")

    # ==== ranking ============================================================

    @Slot(bool, result="QVariantList")
    def rankingLevels(self, session_only: bool) -> list:
        """Niveis que tem nota, para a tela separar quando ha mais de um."""
        return [{"key": k, "label": DIFFICULTY_LABEL[k]} for k in self.lib.levels_sung(session_only)]

    @Slot(int, bool, str, result="QVariantList")
    def ranking(self, song_id: int, session_only: bool, level: str = "") -> list:
        try:
            rows = self.lib.ranking(None if song_id < 0 else song_id, session_only, 50, level or None)
        except ServerError:              # servidor fora do ar: ranking vazio, sem quebrar
            rows = []
        return [{"name": r["name"], "color": r["color"] or "#FF2D95", "best": r["best"] or 0,
                 "runs": r["runs"], "song": r["song"] or "", "photo": self.photoUrl(r["name"]),
                 "speaker": bool(r.get("heard_speaker")),       # o microfone ouviu a caixa: vale, com marca
                 "level": DIFFICULTY_LABEL.get(r.get("difficulty") or "muito_dificil", "")}
                for r in rows]

    @Property("QVariantList", notify=rankingChanged)
    def rankedSongs(self) -> list:
        return [{"id": s["id"], "title": s["title"], "artist": s["artist"] or "",
                 "runs": s["runs"]} for s in self.lib.songs_with_runs()]

    # ==== configuracoes ======================================================

    def _mix(self) -> dict:
        return {"instrumental": 0.8, "guide": 0.0, **(self._store.last("mix", {}) or {})}

    @Property(float, notify=settingsChanged)
    def instrumentalVolume(self) -> float:
        return float(self._mix()["instrumental"])

    @Property(float, notify=settingsChanged)
    def guideVolume(self) -> float:
        return float(self._mix()["guide"])

    @Slot(float, float)
    def setMix(self, instrumental: float, guide: float) -> None:
        self._store.set_last(mix={"instrumental": round(instrumental, 2), "guide": round(guide, 2)})
        self._perform.setMix(instrumental, guide)
        self.settingsChanged.emit()

    @Property(str, notify=settingsChanged)
    def serverAddress(self) -> str:
        return self._store.last("server", "") or ""

    @Slot(str)
    def setServerAddress(self, v: str) -> None:
        self._store.set_last(server=v.strip())
        self.settingsChanged.emit()

    @Property("QVariantMap", constant=True)
    def about(self) -> dict:
        import PySide6
        return {"python": sys.version.split()[0], "pyside": PySide6.__version__,
                "client": str(CLIENT_DIR), "db": str(self.lib.db.path),
                "mode": f"servidor ({self.server.base})" if self.server else "local, nesta máquina"}


class _Remote:
    """O que a pagina dos convidados enxerga do app para o controle remoto.
    Chamado na thread do servidor: comandos viram sinal para a interface."""

    COMMANDS = {"sing", "queue", "next", "screen", "pause", "resume", "start", "finish",
                "restart", "key", "up", "down", "left", "right", "ok", "back", "type", "erase", "mix"}

    def __init__(self, app: "AppBridge") -> None:
        self.app = app

    def unlock(self, pin: str, who: str = "") -> tuple[bool, str]:
        return self.app.pin.check(pin, who)

    def command(self, cmd: str, arg: dict) -> dict:
        """Passa o comando para a interface. {"ask": pergunta} quando ele cortaria quem
        esta cantando: a pagina pergunta e manda de novo, com "force". Pagina aberta
        antes de 23/12/2026 nao manda "asks": ai quem pergunta e a TV."""
        if cmd not in self.COMMANDS:
            return {}
        if cmd == "sing" and arg.get("partner") and not self.app._audio.hasMic2:
            return {"error": "A TV está com um microfone só, e dupla usa dois. Escolha o Microfone 2 na TV, "
                             "em Configurações > Microfone, ou deixe o segundo nome vazio"}
        if cmd in ("next", "sing") and arg.get("asks"):
            q = self.app.cut_question(arg.get("force"))
            if q and (cmd == "sing" or self._any_next()):
                return {"ask": q}
        self.app._remoteRaw.emit(cmd, json.dumps(arg)[:2000])
        return {}

    def _any_next(self) -> bool:
        try:
            return self.app.lib.next_item() is not None
        except (ServerError, OSError):
            return False

    def state(self) -> dict:
        return self.app._remote_state()

    def level(self) -> str:
        return self.app._perform.difficulty

    def reset_ranking(self, pin: str, who: str = "") -> tuple[bool, str]:
        """Zera o ranking (festa e geral) pela pagina do QR. Pede o PIN toda
        vez, mesmo com o controle liberado. Roda fora da thread da interface."""
        ok, msg = self.app.pin.check(pin, who)
        if not ok:
            return False, msg
        try:
            n = self.app.lib.reset_ranking()
        except (OSError, ValueError, ServerError) as e:
            return False, f"Não consegui zerar: {e}"
        self.app._rankReset.emit(int(n))
        return True, f"Ranking zerado. {n} notas ficaram guardadas no histórico."

    def feedbacks(self, pin: str, who: str = "") -> tuple[bool, str, list[dict]]:
        """O que as pessoas escreveram no celular, so com o PIN e toda vez. Roda
        fora da thread da interface."""
        ok, msg = self.app.pin.check(pin, who)
        if not ok:
            return False, msg, []
        try:
            return True, "", self.app.lib.feedbacks()
        except (OSError, ValueError, ServerError) as e:
            return False, f"Não consegui abrir a lista: {e}", []
