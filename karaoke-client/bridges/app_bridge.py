"""Ponte das telas fora da musica: biblioteca, fila, resultado, ranking e
configuracoes. Tudo em modo local (ver engine/library.py).

Avisos que chegam de outras threads (pagina dos convidados, preparo) viram
um sinal Qt; o QML so recarrega listas quando esse sinal chega, nunca por
tique.
"""

from __future__ import annotations

import json
import shutil
import sys
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QImage
from PySide6.QtQuick import QQuickImageProvider

from engine import covers
from engine import preparer as prepmod
from engine.downloader import DEFAULT_YOUTUBE_API, Downloader
from engine.guest_server import DEFAULT_PORT, GuestServer, local_addresses  # leve: aiohttp so no start
from engine.library import TRASH, Library
from engine.photos import PhotoStore
from engine.pin import PinGuard
from engine.server_client import ServerClient, ServerError
from engine.open_library import GuestFetcher, OpenDownloader
from engine.paths import CLIENT_DIR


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


def _offline_safe(fn):
    """Acao do usuario em modo servidor com a internet fora: vira aviso na tela
    em vez de erro solto (e o app segue usavel)."""
    import functools

    @functools.wraps(fn)
    def wrap(self, *a):
        try:
            return fn(self, *a)
        except ServerError:
            self.toast.emit("Sem conexão com o servidor agora. Tente de novo em instantes")
            return None
    return wrap


class AppBridge(QObject):
    libraryChanged = Signal()
    queueChanged = Signal()
    rankingChanged = Signal()
    resultChanged = Signal()
    settingsChanged = Signal()
    singerChanged = Signal()
    remoteChanged = Signal()
    bannerRevChanged = Signal()
    navigate = Signal(str)            # pede ao QML para trocar de tela
    toast = Signal(str)
    _ping = Signal()                  # de qualquer thread para a da interface
    _note = Signal(str)               # aviso vindo de outra thread
    photosChanged = Signal()          # foto de convidado nova ou removida (de qualquer thread)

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
            self.server = ServerClient(server, on_change=self._ping.emit)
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
        self._result: dict = {}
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
        if self.server:
            self.server.start()        # a vigia faz a primeira leitura
            return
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

    def _reload(self) -> None:
        if self.server:
            self.settingsChanged.emit()          # conexao e "pode preparar"
            self._prefetch_next()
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
        for s in found:
            out.append({
                "id": s["id"], "title": s["title"], "artist": s["artist"] or "",
                "duration": s["duration_s"] or 0, "range": s["difficulty"] or 0,
                "state": "ready", "hasLyrics": bool(s["has_lyrics"]),
                "fraction": 1.0, "error": "", "source": "", "dir": s["dir"],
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
                "source": str(src), "dir": "", "banner": "",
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
                "error": self.server.error}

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
        """Modo servidor: baixa a proxima musica da fila enquanto a atual
        toca, para a troca nao esperar download."""
        if getattr(self, "_prefetching", False) or not self.server.online:
            return
        try:
            q = self.lib.next_item()
        except ServerError:              # caiu entre a checagem e a consulta
            return
        if not q:
            return
        self._prefetching = True

        def run():
            try:
                s = self.lib.song(q["song_id"])
                if s:
                    self.server.ensure_local(s["dir"])
            except (ServerError, OSError, ValueError):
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
        s = self.lib.song(song_id)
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
            "measured": bool(comp),
        }

    @Slot(int, str)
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

    # ==== remover musica (com PIN) ===========================================

    @Slot(int, str, result=str)
    def removeSong(self, song_id: int, pin: str) -> str:
        """Devolve "" se removeu, ou o motivo de nao ter removido."""
        ok, msg = self.pin.check(pin)
        if not ok:
            return msg
        s = self.lib.song(song_id)
        try:
            self.lib.trash_song(song_id, prepmod.INBOX)
        except (OSError, ValueError) as e:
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
        if self._remote_errors:
            note += ". Avisos: " + "; ".join(self._remote_errors)
        return note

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
            self._remote, self._remote_errors, self._remote_busy = res, errs, False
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
        return {"preview": True, "volume": 0.5, "view": "grid", **(self._store.last("library_ui", {}) or {})}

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

    @Slot(int, str, result="QVariantMap")
    def previewSources(self, song_id: int, d: str) -> dict:
        """Instrumental e voz da musica, tocados juntos = a musica original.
        No modo servidor, se ainda nao estao no cache, tocam direto do desktop
        (em FLAC, pelo Tailscale)."""
        out = {}
        for key, name in (("inst", "instrumental.wav"), ("voc", "vocals.wav")):
            p = Path(d) / name if d else None
            if p is not None and p.exists():
                out[key] = QUrl.fromLocalFile(str(p)).toString()
            elif self.server and song_id >= 0:
                out[key] = f"{self.server.lib.http.base}/api/songs/{song_id}/file/{name}?flac=1"
            else:
                out[key] = ""
        return out

    # ==== cantar =============================================================

    def _load_for(self, song: dict, singer: str, item: dict | None, partner: str = "") -> None:
        self._current_item = item
        self._perform.setSinger(singer or "Você")
        self._perform.setSinger2(partner or "")
        self._perform.loadFrom(song["dir"])
        self.navigate.emit("perform")

    @Slot(int)
    @_offline_safe
    def singNow(self, song_id: int) -> None:
        s = self.lib.song(song_id)
        if not s:
            return
        self._load_for(s, self._singer, None)

    @Slot(int, str, str)
    @_offline_safe
    def sing(self, song_id: int, singer: str, partner: str) -> None:
        """Cantar agora, solo (partner vazio) ou em dupla."""
        s = self.lib.song(song_id)
        if not s:
            return
        singer = " ".join((singer or self._singer).split())[:40]
        partner = " ".join((partner or "").split())[:40]
        if singer:
            self.setSinger(singer)
        self._load_for(s, singer, None, partner)

    @Slot(int, str, str)
    @_offline_safe
    def enqueueWith(self, song_id: int, singer: str, partner: str) -> None:
        try:
            self.lib.enqueue(singer or self._singer, song_id, "notebook", partner or "")
        except ValueError as e:
            self.toast.emit(str(e))
            return
        self.toast.emit(f"Na fila, posição {len(self.lib.queue())}")

    @Slot(int, str)
    @_offline_safe
    def enqueue(self, song_id: int, singer: str) -> None:
        try:
            r = self.lib.enqueue(singer or self._singer, song_id)
        except ValueError as e:
            self.toast.emit(str(e))
            return
        self.toast.emit(f"Na fila, posição {len(self.lib.queue())}")
        _ = r

    # ==== fila ===============================================================

    @Property("QVariantList", notify=queueChanged)
    def queue(self) -> list:
        return [{"id": q["id"], "singer": q["singer"] or "?", "color": q["color"] or "#FF2D95",
                 "partner": q.get("partner") or "", "partnerColor": q.get("partner_color") or "#00E5FF",
                 "title": q["title"], "artist": q["artist"] or "", "state": q["state"],
                 "playable": bool(q["playable"]), "hasLyrics": bool(q["has_lyrics"]),
                 "guest": q["requested_by"] == "convidado",
                 "photo": self.photoUrl(q["singer"] or ""), "partnerPhoto": self.photoUrl(q.get("partner") or "")}
                for q in self.lib.queue()]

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

    @Slot()
    @_offline_safe
    def startNext(self) -> None:
        q = self.lib.next_item()
        if q is None:
            self.toast.emit("A fila está vazia")
            return
        song = self.lib.song(q["song_id"])
        self.lib.set_queue_state(q["id"], "singing")
        self._load_for(song, q["singer"] or "", q, q.get("partner") or "")

    @Slot()
    def newSession(self) -> None:
        self.lib.new_session()
        self.settingsChanged.emit()
        self.toast.emit("Festa nova: código trocado, fila e ranking da sessão zerados")

    @Property(str, notify=settingsChanged)
    def sessionCode(self) -> str:
        return self.lib.session["token"]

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

    def _on_perform_state(self) -> None:
        st = self._perform.state
        if st == "error" and self._current_item:
            # musica encerrada sem nota (ex.: parou logo no inicio): libera a
            # fila, senao o item fica "cantando agora" para sempre
            try:
                self.lib.set_queue_state(self._current_item["id"], "done")
            except (ServerError, OSError, ValueError):
                pass
            self._current_item = None
            self.queueChanged.emit()
            return
        if st != "finished":
            return
        r = dict(self._perform.result)
        singer = self._perform.singer
        song = self.lib.song_by_dir(Path(self._perform.packageDir))
        info = {"singer": singer, "saved": False, "demo": self._demo,
                "bestBefore": -1.0, "rank": 0, "rankOf": 0,
                "title": self._perform.title, "artist": self._perform.artist}
        duet = r.pop("duet", None)
        if song and not self._demo and singer:
            pid = self.lib.save_performance(song["id"], singer, r)
            bb = self.lib.best_before(song["id"], singer, pid)
            pos, n = self.lib.rank_of(singer)
            info.update(saved=True, bestBefore=-1.0 if bb is None else bb, rank=pos, rankOf=n)
        if duet:
            # cada pessoa entra no ranking com a propria nota; a soma e da dupla
            r2 = duet["r2"]
            d = {"singer2": duet["singer2"], "total2": r2.get("total", 0), "sum": duet["sum"],
                 "rejected2": bool(r2.get("rejected")), "crosstalk": duet.get("crosstalk", {}),
                 "dims2": {k: r2.get(k, 0) for k in ("pitch", "timing", "stability", "dynamics", "coverage")},
                 "rank2": 0}
            if song and not self._demo and duet["singer2"]:
                self.lib.save_performance(song["id"], duet["singer2"], r2)
                d["rank2"], _n = self.lib.rank_of(duet["singer2"])
                info["rankOf"] = _n
            info["duet"] = d
        if self._current_item:
            self.lib.set_queue_state(self._current_item["id"], "done")
            self._current_item = None
        self._result = {**r, **info}
        self.resultChanged.emit()
        self.rankingChanged.emit()
        self.navigate.emit("result")

    @Property("QVariantMap", notify=resultChanged)
    def result(self) -> dict:
        return self._result

    @Property(bool, notify=queueChanged)
    def hasNext(self) -> bool:
        return self.lib.next_item() is not None

    @Slot()
    def singAgain(self) -> None:
        self._perform.restart()
        self.navigate.emit("perform")

    # ==== ranking ============================================================

    @Slot(int, bool, result="QVariantList")
    def ranking(self, song_id: int, session_only: bool) -> list:
        try:
            rows = self.lib.ranking(None if song_id < 0 else song_id, session_only)
        except ServerError:              # servidor fora do ar: ranking vazio, sem quebrar
            rows = []
        from scoring import DIFFICULTY_LABEL
        return [{"name": r["name"], "color": r["color"] or "#FF2D95", "best": r["best"] or 0,
                 "runs": r["runs"], "song": r["song"] or "", "photo": self.photoUrl(r["name"]),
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
