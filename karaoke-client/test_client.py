"""Verificacoes do motor do cliente, sem microfone e sem janela.

Uso: python test_client.py
"""

from __future__ import annotations

import queue
import os
import sys
import time
from pathlib import Path

import numpy as np

from engine import paths  # noqa: F401
from engine.realtime import Analyzer, NOISE_S, SUSTAIN_S

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'ok ' if ok else 'FALHOU'}  {name}  {detail}")
    if not ok:
        FAILS.append(name)


class FakeSource:
    """Fonte que entrega blocos prontos, sem ritmo de tempo real."""

    def __init__(self, signal: np.ndarray, sr: int) -> None:
        self.samplerate, self.hop = sr, sr // 100
        self.queue: queue.Queue[np.ndarray] = queue.Queue()
        self.overflows = 0
        for i in range(0, signal.size - self.hop + 1, self.hop):
            self.queue.put(signal[i:i + self.hop].astype(np.float32))

    def start(self) -> None: ...
    def stop(self) -> None: ...


def tone(midi: float, dur: float, sr: int, amp: float = 0.2, vibrato_cents: float = 0.0) -> np.ndarray:
    t = np.arange(int(dur * sr)) / sr
    f = 440 * 2 ** ((midi - 69) / 12) * 2 ** (vibrato_cents / 1200 * np.sin(2 * np.pi * 5.5 * t))
    ph = 2 * np.pi * np.cumsum(f) / sr
    return amp * sum(np.sin(k * ph) / k for k in range(1, 5))


def run(analyzer: Analyzer, seconds: float, measure: str | None = None) -> list[dict]:
    if measure:
        analyzer.begin_measure(measure)
    analyzer.start()
    snaps, end = [], time.time() + seconds
    while time.time() < end:
        snaps.append(analyzer.snapshot())
        if not analyzer.source.queue.qsize() and measure is None:
            break
        time.sleep(0.01)
    time.sleep(0.2)
    snaps.append(analyzer.snapshot())
    analyzer.stop()
    return snaps


def perform_checks() -> None:
    """Execucao inteira sem placa de som: o 'cantor' e o guia vocal da musica.

    Precisa do pacote em E:\\karaoke\\preparado; pula se nao existir.
    """
    from pathlib import Path
    from engine import package
    from engine.player import DemoPlayer
    from engine.session import PerformSession

    pkg_dir = Path(__file__).resolve().parent.parent / "preparado"
    print("\n== execucao (pacote real, 8x mais rapido) ==")
    if not (pkg_dir / "notes.json").exists():
        print("  --   pulado: sem pacote em", pkg_dir)
        return
    before = set(pkg_dir.glob("performance_*.json"))

    pkg = package.load(pkg_dir, 48000)
    check("reamostra para a taxa do dispositivo",
          abs(pkg.duration - len(pkg.reference.midi) * pkg.reference.hop) < 0.5,
          f"{pkg.duration:.1f} s a 48 kHz")
    if pkg.lyrics:
        ls = pkg.lyrics["lines"]
        starts = [l["start"] for l in ls]
        check("letra em ordem de tempo", starts == sorted(starts), f"{len(ls)} linhas")
        inside = all(l["start"] - 0.01 <= w["t"] <= l["end"] + 0.01 for l in ls for w in l["words"])
        check("palavras dentro da propria linha", inside)
        check("letra dentro da musica", 0 <= starts[0] and ls[-1]["end"] <= pkg.duration)
    player = DemoPlayer(pkg.instrumental, pkg.guide, 48000, 480, speed=8)
    s = PerformSession(pkg, player, 0.0, None, save=False)
    s.start(); player.start(); player.play()
    judged = 0
    while not player.finished.is_set():
        time.sleep(0.1)
        judged += len(s.snapshot()["judged"])
    s.drain()
    judged += len(s.snapshot()["judged"])
    r = s.final()
    check("todas as notas julgadas ao vivo", judged == len(pkg.notes), f"{judged}/{len(pkg.notes)}")
    check("nota final calculada", 0 < r["total"] <= 100, f"total {r['total']}")
    check("clock alinhado (sem deslocamento)", abs(r["time_offset"]) <= 0.03, f"{r['time_offset']:+.2f} s")
    check("sem erro de oitava", r["octave_offset"] == 0)
    check("voz original nao e confundida com caixa", r["rejected"] is False, f"vazamento {r['bleed']}")
    check("altura do instrumental no pacote", pkg.playback_midi is not None
          and (pkg_dir / "playback_pitch.npy").exists())
    check("voz original passa no detector pela nota",
          r["bleed_pitch"]["excess"] < 0.15 and not r["bleed_warned"],
          f"excesso {r['bleed_pitch']['excess']} (limite 0,15), sem aviso ao vivo")

    # Microfone ouvindo a caixa: o "cantor" e o proprio instrumental tocando.
    # O volume do forro quase nao varia, por isso o detector por volume nao
    # basta; o detector pela nota precisa recusar e avisar durante a musica.
    import numpy as _np
    from engine.player import DemoPlayer as _DP
    p2 = _DP(pkg.instrumental, pkg.instrumental * 0.3, 48000, 480, speed=8)
    s2 = PerformSession(pkg, p2, 0.0, None, save=False)
    s2.start(); p2.start(); p2.play()
    warned = False
    while not p2.finished.is_set():
        time.sleep(0.1)
        warned = warned or s2.snapshot()["bleedWarn"]
    s2.drain()
    r2 = s2.final()
    check("caixa no microfone e recusada pela nota",
          r2["rejected"] and r2["bleed_pitch"]["excess"] >= 0.15,
          f"excesso {r2['bleed_pitch']['excess']}, volume {r2['bleed']}")
    check("aviso ao vivo de caixa no microfone", warned)
    check("demonstracao nao grava arquivo", set(pkg_dir.glob("performance_*.json")) == before)

    # Dupla: a voz original se reveza entre os dois microfones a cada 10 s, e
    # cada microfone tambem capta o colega a -20 dB (dois headsets na sala).
    from engine.session import drop_crosstalk
    p3 = _DP(pkg.instrumental, pkg.guide, 48000, 480, speed=8, duet=True)
    sa = PerformSession(pkg, p3, 0.0, None, save=False)
    sb = PerformSession(pkg, p3, 0.0, None, save=False, source=p3.queue2)
    sa.start(); sb.start(); p3.start(); p3.play()
    while not p3.finished.is_set():
        time.sleep(0.1)
    sa.drain(); sb.drain()
    raw_a, raw_b = sa.final(), sb.final()
    fa, fb, info = drop_crosstalk(sa.arrays(), sa.comp_s, sb.arrays(), sb.comp_s, sa.hop_s)
    ra, rb = sa.final(fa), sb.final(fb)
    check("dupla: cada microfone tem a propria trilha",
          0 < ra["total"] < r["total"] and 0 < rb["total"] < r["total"],
          f"pessoa 1 {ra['total']}, pessoa 2 {rb['total']}, solo {r['total']}, soma {ra['total'] + rb['total']:.1f}")
    check("dupla: voz do colega no meu microfone e descartada",
          info["dropped_1"] > 100 and info["dropped_2"] > 100
          and ra["coverage"] < raw_a["coverage"] and rb["coverage"] < raw_b["coverage"],
          f"quadros descartados {info['dropped_1']}/{info['dropped_2']}; cobertura "
          f"{raw_a['coverage']:.0f}->{ra['coverage']:.0f} e {raw_b['coverage']:.0f}->{rb['coverage']:.0f}")
    # cantar junto, cada um no seu microfone e com volume parecido, nao e cortado
    m = sa.arrays()
    same = drop_crosstalk(m, 0.0, (m[0].copy(), m[1] * 0.8), 0.0, sa.hop_s)[2]
    check("dupla: unissono com volume parecido nao e cortado",
          same["dropped_1"] == 0 and same["dropped_2"] == 0)


def local_checks() -> None:
    """Fases 4 a 8 em modo local: banco, fila, ranking, convidados, preparo."""
    import json as _json
    import tempfile
    import time as _time
    import urllib.error
    import urllib.request

    from engine.guest_server import GuestServer
    from engine.library import Library
    from engine import preparer as prepmod

    print("\nmodo local (biblioteca, fila, ranking, convidados)")
    tmp = Path(tempfile.mkdtemp())
    lib = Library(tmp / "k.db")
    check("biblioteca acha o pacote preparado", lib.scan() >= 1 and lib.scan() == 0, "segunda varredura nao duplica")
    sid = lib.songs()[0]["id"]
    check("busca sem acento", len(lib.songs("JOAO gomes")) >= 1)

    lib.enqueue("Ana", sid)
    b = lib.enqueue("Bia", sid, "convidado")
    for _ in range(2):
        lib.enqueue("bia ", sid, "convidado")
    try:
        lib.enqueue("BIA", sid, "convidado")
        over = False
    except ValueError:
        over = True
    check("limite de 3 pendentes por convidado", over)
    check("nome casa sem acento e caixa", len({q["singer"] for q in lib.queue()}) == 2)
    lib.move(b["id"], 0)
    check("reordenar a fila", lib.queue()[0]["singer"] == "Bia")

    p1 = lib.save_performance(sid, "Ana", {"total": 60.0, "bleed": 0.1, "version": 1})
    p2 = lib.save_performance(sid, "Ana", {"total": 70.0, "bleed": 0.1, "version": 1})
    lib.save_performance(sid, "Caio", {"total": 99.0, "bleed": 0.8, "rejected": True, "version": 1})
    rk = lib.ranking()
    check("ranking por melhor nota, recusada fora",
          [r["name"] for r in rk] == ["Ana"] and rk[0]["best"] == 70.0 and rk[0]["runs"] == 2)
    check("melhor anterior da pessoa", lib.best_before(sid, "ana", p2) == 60.0 and lib.best_before(sid, "ana", p1) == 70.0)
    check("sugestao de perfil por nome parecido", "Ana" in lib.suggest_singers("ana") and "Caio" in lib.suggest_singers("Kaio"))

    import tempfile as _tf
    from engine.photos import PhotoStore
    _photo_dir = _tf.TemporaryDirectory(ignore_cleanup_errors=True)
    photos = PhotoStore(Path(_photo_dir.name))
    gs = GuestServer(lib, port=18765, photos=photos)
    gs.start()
    tok = lib.session["token"]
    base = "http://127.0.0.1:18765"

    def call(path, body=None):
        req = urllib.request.Request(base + path, _json.dumps(body).encode() if body else None,
                                     {"Content-Type": "application/json"})
        try:
            return 200, _json.loads(urllib.request.urlopen(req, timeout=5).read())
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    check("pagina dos convidados no ar", gs.running, gs.error)
    check("codigo errado recusado", call("/api/session?s=ERRADO")[0] == 403)
    code, songs = call(f"/api/songs?s={tok}&q=dengo")
    check("convidado busca musica", code == 200 and songs and songs[0]["state"] == "ready")
    code, r = call("/api/queue", {"s": tok, "name": "Duda", "song_id": sid})
    check("convidado entra na fila", code == 200 and r["position"] >= 1)
    code, mine = call(f"/api/mine?s={tok}&name=duda")
    check("minha fila mostra quantos antes", code == 200 and mine and mine[0]["ahead"] >= 1)
    # foto opcional do convidado: so JPEG, fica nesta maquina, pode remover
    import base64 as _b64
    from PySide6.QtGui import QImage as _QI, QColor as _QC
    from PySide6.QtCore import QBuffer as _QB, QByteArray as _QBA
    img = _QI(320, 320, _QI.Format.Format_RGB32); img.fill(_QC("#FF2D95"))
    ba = _QBA(); buf = _QB(ba); buf.open(_QB.OpenModeFlag.WriteOnly); img.save(buf, "JPG", 85)
    jpg = bytes(ba.data())
    code, _r = call("/api/photo", {"s": tok, "name": "Duda", "data": "data:image/jpeg;base64," + _b64.b64encode(jpg).decode()})
    got = photos.path("duda")
    check("foto do convidado salva (nome sem diferenca de maiuscula)", code == 200 and got is not None and got.read_bytes() == jpg,
          f"{len(jpg)} bytes")
    code, _r = call("/api/photo", {"s": tok, "name": "Duda", "data": _b64.b64encode(b"<svg>nao</svg>").decode()})
    check("foto que nao e JPEG recusada", code == 400 and photos.path("Duda").read_bytes() == jpg)
    check("foto com codigo errado recusada", call("/api/photo", {"s": "ERRADO", "name": "Duda", "data": ""})[0] == 403)
    code, rk = call(f"/api/ranking?s={tok}&all=1")
    photos.save("Ana", jpg)
    code, rk = call(f"/api/ranking?s={tok}&all=1")
    check("convidado ve o ranking, com a foto de quem tem",
          code == 200 and [(r["pos"], r["name"], r["photo"]) for r in rk][:1] == [(1, "Ana", True)],
          f"{len(rk) if code == 200 else code} pessoa(s)")
    photos.delete("Ana")
    check("ranking com codigo errado recusado", call("/api/ranking?s=ERRADO")[0] == 403)
    code, _r = call("/api/photo", {"s": tok, "name": "Duda", "data": ""})
    check("convidado remove a propria foto", code == 200 and photos.path("Duda") is None)
    code, page = 200, urllib.request.urlopen(base + "/?s=" + tok, timeout=5).read()
    check("pagina leve", len(page) < 30_000, f"{len(page)} bytes, sem dependencia externa")
    gs.stop()

    # Preparo: arquivo que nao existe termina em falha legivel, sem travar
    if prepmod.available():
        changes = []
        pr = prepmod.Preparer(on_change=lambda: changes.append(1))
        fake = tmp / "nao-existe.mp3"
        pr.submit(fake)
        t0 = _time.time()
        while pr.jobs[str(fake)]["state"] not in ("done", "failed") and _time.time() - t0 < 60:
            _time.sleep(0.2)
        j = pr.jobs[str(fake)]
        check("preparo com erro vira falha legivel", j["state"] == "failed" and j["error"], j["error"][:60])


def media_checks() -> None:
    """Capas, busca e download, sem internet: as respostas das fontes sao falsas."""
    import json as _json
    import tempfile
    from engine import covers, downloader, preparer
    from engine.remote import Candidate, net
    print("\ncapas, busca e download (sem internet)")

    # -- capa: titulo exato vence; versao de estudio nao leva a capa do ao vivo
    deezer = {"data": [
        {"title": "Dengo", "artist": {"name": "Joao Gomes"}, "album": {"title": "Estudio", "cover_xl": "u-estudio"}},
        {"title": "Dengo (Ao Vivo)", "artist": {"name": "João Gomes"}, "album": {"title": "Ao Vivo", "cover_xl": "u-aovivo"}},
        {"title": "Dengo (Ao Vivo)", "artist": {"name": "Outra Pessoa"}, "album": {"title": "X", "cover_xl": "u-outra"}},
    ]}
    got_urls = []
    real_get, real_json = net.get, net.get_json

    def fake_json(url, params=None, **kw):
        if "musicbrainz" in url:
            raise net.NetError("HTTP 503 em musicbrainz.org")      # como no teste real
        return deezer

    def fake_get(url, *a, **kw):
        got_urls.append(url)
        return b"\xff\xd8" + b"0" * 5000
    net.get_json, net.get = fake_json, fake_get
    covers.net.get_json, covers.net.get = fake_json, fake_get
    try:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            src = covers.fetch_banner(d, "João Gomes", "Dengo (Ao Vivo)")
            check("capa do ao vivo, nao a de estudio", src is not None and got_urls == ["u-aovivo"],
                  f"{src} {got_urls}")
            check("capa gravada no pacote", (d / "banner.jpg").stat().st_size > 2000
                  and not covers.needs_banner(d))
            got_urls.clear()
            (d / "banner.jpg").unlink()
            deezer["data"] = []
            check("sem capa: registra e nao insiste na proxima abertura",
                  covers.fetch_banner(d, "Ninguem", "Nada") is None and not covers.needs_banner(d)
                  and covers.needs_banner(d, 0))
    finally:
        net.get, net.get_json = real_get, real_json
        covers.net.get, covers.net.get_json = real_get, real_json

    # -- busca: uma fonte quebrada nao derruba a outra; download grava a origem
    class Fonte:
        api_version = 1

        def __init__(self, name, fail=False):
            from engine.remote import Registry  # noqa: F401
            from providers.base import Capabilities
            self.name, self.fail = name, fail
            self.capabilities = Capabilities(can_search=True)

        def search(self, q, limit=20):
            if self.fail:
                raise RuntimeError("fora do ar")
            return [Candidate(provider=self.name, external_id="1", title="Xamego", artist="Luiz Gonzaga",
                              license="domínio público", source_url="x"),
                    Candidate(provider=self.name, external_id="2", title="Proibida", artist="A",
                              may_fetch=False)]

        def resolve(self, u): return None

        def fetch(self, c, staging):
            staging.mkdir(parents=True, exist_ok=True)
            f = staging / "faixa.mp3"
            f.write_bytes(b"ID3")
            return f

    with tempfile.TemporaryDirectory() as td:
        inbox = Path(td)
        old_inbox = downloader.INBOX
        downloader.INBOX = inbox
        try:
            dl = downloader.Downloader()
            from engine.remote import Registry
            dl.reg = Registry()
            dl.reg.register(Fonte("internet_archive"))
            dl.reg.register(Fonte("jamendo", fail=True))
            res, errs = dl.search("xamego")
            check("fonte quebrada vira aviso, a outra responde",
                  len(res) == 2 and len(errs) == 1 and "Jamendo" in errs[0], f"{len(res)} {errs}")
            check("faixa sem autorizacao nao baixa",
                  not res[1]["allowed"])
            try:
                dl.download(res[1]["key"])
                check("download proibido recusado", False)
            except Exception as e:
                check("download proibido recusado", "autoriza" in str(e), str(e))
            path, artist, title = dl.download(res[0]["key"])
            info = preparer.source_info(path)
            check("baixada com nome Artista - Titulo e origem ao lado",
                  path.name == "Luiz Gonzaga - Xamego.mp3" and info.get("license") == "domínio público"
                  and info.get("artist") == "Luiz Gonzaga", path.name)
            p2, _, _ = dl.download(res[0]["key"])
            check("segunda copia nao sobrescreve", p2.name == "Luiz Gonzaga - Xamego (2).mp3", p2.name)
            old_p = preparer.INBOX
            preparer.INBOX = inbox
            try:
                pend = sorted(x.name for x in preparer.Preparer(lambda: None).pending_sources(set()))
            finally:
                preparer.INBOX = old_p
            check("so o audio fica pendente, nao o .source.json",
                  pend == ["Luiz Gonzaga - Xamego (2).mp3", "Luiz Gonzaga - Xamego.mp3"], str(pend))
        finally:
            downloader.INBOX = old_inbox
    _ = _json


def pin_trash_checks() -> None:
    """PIN e remocao para a lixeira, em pastas temporarias."""
    import shutil
    import tempfile
    from engine import library as libmod
    from engine.pin import PinGuard
    print("\nremover musica com PIN")

    class Store:
        def __init__(self): self.d = {}
        def last(self, k, default=None): return self.d.get(k, default)
        def set_last(self, **kv): self.d.update(kv)

    st = Store()
    g = PinGuard(st)
    pin = os.environ.get("KARAOKE_TEST_PIN", "")
    check("PIN errado recusado", g.check("0000") == (False, "PIN errado"))
    if pin:
        check("PIN padrao aceito", g.check(pin)[0])
    ok, _ = g.change("1111", "4321")
    check("troca exige o PIN atual", not ok)
    g2 = PinGuard(Store())
    g2.store.set_last(pin=None)
    for _ in range(5):
        g2.check("9999")
    check("5 erros bloqueiam por um tempo", g2.locked_for() > 50 and not g2.check("9999")[0])

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        src_pkg = Path(__file__).resolve().parent.parent / "preparado"
        pkg = td / "pacotes" / "teste"
        pkg.mkdir(parents=True)
        for f in ("instrumental.wav", "reference.npz", "notes.json"):
            shutil.copy2(src_pkg / f, pkg / f)
        (pkg / "meta.json").write_text('{"source": "teste.mp3", "title": "Teste"}', encoding="utf-8")
        inbox = td / "musicas"
        inbox.mkdir()
        (inbox / "teste.mp3").write_bytes(b"ID3")
        old_trash = libmod.TRASH
        libmod.TRASH = td / "lixeira"
        try:
            lib = libmod.Library(td / "k.db", roots=[td / "pacotes"])
            lib.scan()
            sid = lib.songs()[0]["id"]
            lib.enqueue("Ana", sid)
            dest = lib.trash_song(sid, inbox)
            check("removida sai da lista e da fila", lib.songs() == [] and lib.queue() == [])
            check("pasta e audio de origem vao para a lixeira, nada apagado",
                  (dest / "instrumental.wav").exists() and (dest / "teste.mp3").exists()
                  and not pkg.exists() and not (inbox / "teste.mp3").exists())
            lib.scan()
            check("nova varredura nao traz de volta", lib.songs() == [])
        finally:
            libmod.TRASH = old_trash


def qml_checks() -> None:
    """Carrega a interface inteira sem janela e falha em qualquer aviso de QML."""
    import subprocess
    print("\ninterface")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    code = (
        "import sys, tempfile; sys.argv=['main.py','--no-guests','--offline','--server','','--db',tempfile.mktemp(),"
        "'--screenshot',tempfile.mktemp(suffix='.png'),'--after','1.5'];"
        "import main; sys.exit(main.main())"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=str(Path(__file__).parent), env=env,
                         capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    noise = [l for l in (out.stdout + out.stderr).splitlines()
             if ("qml" in l.lower() or "warning" in l.lower() or "error" in l.lower())
             and "propagateSizeHints" not in l]
    check("todas as telas carregam sem aviso", out.returncode == 0 and not noise,
          noise[0][:120] if noise else "7 telas")


def lyric_checks() -> None:
    """Letra completa (11/12/2026): o que aparece na tela e o que falta."""
    print("\n== letra completa ==")
    from bridges.perform_bridge import display_lines
    w = lambda t, e, x: {"t": t, "e": e, "w": x}
    lines = [
        {"start": 10.0, "end": 11.0, "ok": True, "words": [w(10.0, 10.5, "O"), w(10.5, 11.0, "coração")]},
        {"start": 10.2, "end": 12.0, "ok": True, "words": [w(10.2, 11.0, "Todo"), w(11.0, 12.0, "mundo")]},
        {"start": 14.0, "end": 15.0, "ok": True, "origin": "transcrita", "words": [w(14.0, 15.0, "oi")]},
        {"start": 12.5, "end": 12.9, "ok": True, "words": [w(12.5, 12.9, "antes")]},
    ]
    d = display_lines(lines)
    check("linhas quase juntas viram uma so na tela (nenhuma some)",
          len(d) == 3 and [x["w"] for x in d[0]["words"]] == ["O", "coração", "Todo", "mundo"],
          f"{len(lines)} linhas -> {len(d)} na tela")
    check("linhas em ordem de tempo e palavras sem voltar no tempo",
          [x["start"] for x in d] == sorted(x["start"] for x in d)
          and all(a["t"] <= b["t"] for x in d for a, b in zip(x["words"], x["words"][1:])))
    check("linha transcrita marcada para a tela", d[2]["transcribed"] is True and d[1]["transcribed"] is False)

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "karaoke-slice"))
    import lyrics as ly
    hop = 0.01
    midi = np.full(3000, np.nan)          # 30 s
    midi[100:500] = 60                    # voz 1-5 s, com letra
    midi[1000:1400] = 62                  # voz 10-14 s, sem letra
    midi[2000:2080] = 64                  # 0,8 s de voz: respiro, nao lacuna
    L = [ly.Line("a b", 1.0, [ly.Word("a", "a", 1.0, 3.0), ly.Word("b", "b", 3.0, 5.0)])]
    gaps = ly.voiced_gaps(L, midi, hop)
    check("acha voz sem letra e ignora respiro curto",
          len(gaps) == 1 and abs(gaps[0][0] - 10.0) < 0.05 and abs(gaps[0][1] - 14.0) < 0.05,
          f"{gaps}")
    check("cobertura da voz pela letra", abs(ly.coverage(L, midi, hop) - 400 / 880) < 0.02,
          f"{ly.coverage(L, midi, hop) * 100:.0f}%")
    check("frase inventada conhecida do Whisper e barrada",
          any(h in ly._clean("I'll see you next time.") for h in ly.HALLUCINATIONS)
          and not any(h in ly._clean("Ai que xamego bom") for h in ly.HALLUCINATIONS))


def main() -> int:
    for sr in (44100, 48000):
        print(f"\n== {sr} Hz ==")

        # 1. Altura de uma nota conhecida
        a = Analyzer(FakeSource(tone(57.0, 1.0, sr), sr))
        snaps = run(a, 3)
        last = [s for s in snaps if not np.isnan(s["midi"])]
        m = last[-1]["midi"] if last else float("nan")
        check("A3 detectado", abs(m - 57.0) * 100 < 5, f"midi {m:.3f}")
        hist = [v for v in snaps[-1]["history"] if not np.isnan(v)]
        check("historico de 3 s preenchido", len(hist) > 50, f"{len(hist)} quadros com voz")

        # 2. Ruido de fundo: silencio com ruido fraco
        noise = np.random.default_rng(1).normal(0, 0.0008, int((NOISE_S + 0.5) * sr))
        a = Analyzer(FakeSource(noise, sr))
        res = next((s["result"] for s in run(a, 3, "noise") if s["result"]), None)
        ok = res is not None and 0.002 <= res["suggestedGate"] <= 0.05 and res["floor"] < 0.002
        check("afericao de ruido", ok, f"{res}")

        # 3. Nota sustentada firme: nota alta
        sig = tone(60.0, SUSTAIN_S + 0.5, sr, vibrato_cents=5)
        a = Analyzer(FakeSource(sig, sr))
        res = next((s["result"] for s in run(a, 3, "sustain") if s["result"]), None)
        check("sustentada firme", bool(res and res["ok"] and res["score"] > 90),
              f"score {res and res.get('score'):.1f}, oscilacao {res and res.get('spreadCents'):.1f} c")

        # 4. Nota sustentada tremida: nota menor
        sig = tone(60.0, SUSTAIN_S + 0.5, sr, vibrato_cents=80)
        a = Analyzer(FakeSource(sig, sr))
        res2 = next((s["result"] for s in run(a, 3, "sustain") if s["result"]), None)
        check("sustentada tremida pontua menos", bool(res2 and res2["ok"] and res2["score"] < res["score"] - 20),
              f"score {res2 and res2.get('score'):.1f}")

        # 5. Sem voz: resultado recusado, nao nota inventada
        a = Analyzer(FakeSource(np.zeros(int((SUSTAIN_S + 0.5) * sr)), sr))
        res = next((s["result"] for s in run(a, 3, "sustain") if s["result"]), None)
        check("sustentada sem voz e recusada", bool(res and res["ok"] is False), f"{res}")

    # 6. Gate alterado em execucao chega ao detector
    a = Analyzer(FakeSource(tone(57.0, 0.5, 44100, amp=0.003), 44100))
    a.rms_gate = 0.0005
    snaps = run(a, 2)
    check("gate ajustavel em execucao", any(not np.isnan(s["midi"]) for s in snaps), "voz fraca detectada com gate baixo")

    perform_checks()
    local_checks()
    media_checks()
    pin_trash_checks()
    lyric_checks()
    qml_checks()

    print(f"\n{'TUDO OK' if not FAILS else str(len(FAILS)) + ' falha(s): ' + ', '.join(FAILS)}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
