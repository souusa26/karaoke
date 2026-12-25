"""Cliente nativo do karaoke.

Uso:
    python main.py                 abre o app
    python main.py --demo          voz sintetica no lugar do microfone
    python main.py --screen mic    abre direto numa tela (mic, perform, result,
                                   library, queue, settings, ranking)
    python main.py --screenshot arquivo.png [--after 3]
                                   salva a janela apos N segundos e fecha
    python main.py --package PASTA --play
                                   carrega um pacote e comeca a tocar
"""

from __future__ import annotations

import argparse
import ctypes
import sys
import time
from pathlib import Path

T_START = time.perf_counter()

from engine import paths  # noqa: F401,E402  (shared/ no sys.path antes de tudo)

from PySide6.QtCore import QObject, Property, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QFontDatabase, QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

from bridges.app_bridge import AppBridge, QrProvider  # noqa: E402
from bridges.audio_bridge import AudioBridge  # noqa: E402
from bridges.perform_bridge import PerformBridge  # noqa: E402
from engine.settings_store import SettingsStore  # noqa: E402

CLIENT_DIR = Path(__file__).resolve().parent
SCREENS = ["mic", "perform", "result", "library", "queue", "settings", "ranking"]


class TypeFamilies(QObject):
    """Familias de fonte resolvidas uma vez. Inter e Archivo Black sao as do
    plano; se nao estiverem instaladas nem em qml/fonts, cai para Segoe UI,
    que todo Windows tem. Coloque os .ttf em qml/fonts para usar as do plano."""

    changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        fonts_dir = CLIENT_DIR / "qml" / "fonts"
        if fonts_dir.is_dir():
            for f in list(fonts_dir.glob("*.ttf")) + list(fonts_dir.glob("*.otf")):
                QFontDatabase.addApplicationFont(str(f))
        fams = set(QFontDatabase.families())
        self._text = "Inter" if "Inter" in fams else "Segoe UI"
        self._display = ("Archivo Black" if "Archivo Black" in fams
                         else "Inter" if "Inter" in fams else "Segoe UI")
        self._mono = "Cascadia Mono" if "Cascadia Mono" in fams else "Consolas"

    @Property(str, notify=changed)
    def text(self) -> str:
        return self._text

    @Property(str, notify=changed)
    def display(self) -> str:
        return self._display

    @Property(str, notify=changed)
    def mono(self) -> str:
        return self._mono


def keep_screen_on() -> bool:
    """Pede ao Windows para nao apagar a tela nem dormir com o app aberto.
    Durante uma musica ninguem toca no mouse nem no teclado, e a TV escurecia no
    meio do canto: na bateria o padrao medido foi 3 min (22/12/2026). O pedido
    vale so para esta thread e acaba sozinho quando o app fecha."""
    ES_SYSTEM_REQUIRED, ES_DISPLAY_REQUIRED, ES_CONTINUOUS = 0x1, 0x2, 0x80000000
    try:
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(
            ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED))
    except (AttributeError, OSError):        # fora do Windows
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description="Cliente do karaoke")
    ap.add_argument("--demo", action="store_true", help="voz sintetica, sem microfone")
    ap.add_argument("--screen", choices=SCREENS, default=None)
    ap.add_argument("--autostart", action="store_true", help="abre o microfone ao iniciar")
    ap.add_argument("--screenshot", type=Path, default=None)
    ap.add_argument("--after", type=float, default=3.0)
    ap.add_argument("--package", type=Path, default=None, help="pasta do pacote preparado")
    ap.add_argument("--play", action="store_true", help="carrega o pacote e comeca a tocar")
    ap.add_argument("--singer", default=None, help="nome de quem canta (com --play)")
    ap.add_argument("--db", type=Path, default=None, help="banco local alternativo (testes)")
    ap.add_argument("--port", type=int, default=8080, help="porta da pagina dos convidados")
    ap.add_argument("--no-guests", action="store_true", help="nao abre a pagina dos convidados")
    ap.add_argument("--offline", action="store_true", help="nao busca capas na internet (testes)")
    ap.add_argument("--server", default=None,
                    help="endereco do servidor (ex.: 100.x.y.z:8765). Padrao: o das Configuracoes; "
                         "'' forca o modo local")
    args = ap.parse_args()

    app = QGuiApplication(sys.argv)
    app.setApplicationName("Karaoke")
    app.setOrganizationName("Karaoke")

    store = SettingsStore()
    audio = AudioBridge(store, demo=args.demo)
    perform = PerformBridge(audio, args.package)
    families = TypeFamilies()
    appb = AppBridge(audio, perform, store, demo=args.demo, db_path=args.db, port=args.port,
                     offline=args.offline,
                     server=store.last("server", "") if args.server is None else args.server)

    engine = QQmlApplicationEngine()
    ctx = engine.rootContext()
    ctx.setContextProperty("audio", audio)
    ctx.setContextProperty("perform", perform)
    ctx.setContextProperty("typeFamilies", families)
    ctx.setContextProperty("app", appb)
    engine.addImageProvider("qr", QrProvider())
    engine.load(str(CLIENT_DIR / "qml" / "Main.qml"))
    if not engine.rootObjects():
        print("falha ao carregar o QML", file=sys.stderr)
        return 1

    win = engine.rootObjects()[0]
    if args.screen:
        win.setProperty("current", SCREENS.index(args.screen))
    print(f"app aberto em {(time.perf_counter() - T_START) * 1000:.0f} ms")
    if not args.screenshot:
        keep_screen_on()
    # depois da janela: nem a copia do banco nem a pagina dos convidados
    # atrasam a abertura
    QTimer.singleShot(0, appb.backup_database)
    if not args.no_guests:
        QTimer.singleShot(0, appb.start_guest_server)

    if args.play:
        win.setProperty("current", SCREENS.index("perform"))
        if args.singer:
            perform.setSinger(args.singer)
        def autoplay() -> None:
            if perform.state == "ready":
                perform.play()
            elif perform.state in ("loading", "empty"):
                QTimer.singleShot(100, autoplay)
        perform.load()
        QTimer.singleShot(100, autoplay)
    elif args.demo or args.autostart:
        audio.start()

    if args.screenshot:
        def grab() -> None:
            img = win.screen().grabWindow(win.winId())
            img.save(str(args.screenshot))
            print(f"captura salva em {args.screenshot}")
            app.quit()
        QTimer.singleShot(int(args.after * 1000), grab)

    app.aboutToQuit.connect(appb.shutdown)
    app.aboutToQuit.connect(perform.shutdown)
    app.aboutToQuit.connect(audio.stop)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
