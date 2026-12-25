"""Verificacoes do motor do cliente, sem microfone e sem janela.

Uso: python test_client.py                   todas as partes, ao mesmo tempo
     python test_client.py fila server ...   so as partes pedidas (nomes em PARTS)
"""

from __future__ import annotations

import queue
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

from engine import paths  # noqa: F401
from engine.realtime import Analyzer, NOISE_S, SUSTAIN_S

FAILS: list[str] = []

# A janela escondida dos testes nao acha as fontes sozinha: sem isto cada letra
# vira um quadrado, e as medidas de tela falham sem nada estar errado (23/12/2026)
os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"))


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"  {'ok ' if ok else 'FALHOU'}  {name}  {detail}")
    if not ok:
        FAILS.append(name)


def qt_app():
    """Um QGuiApplication sem janela, o mesmo para todos os testes do processo."""
    from PySide6.QtGui import QGuiApplication
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QGuiApplication.instance() or QGuiApplication([])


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


def _real_package(title: str):
    """Pacote preparado de verdade (E:\\karaoke\\preparado), ou None: ai a parte e pulada."""
    from engine import package
    pkg_dir = Path(__file__).resolve().parent.parent / "preparado"
    print(f"\n== {title} ==")
    if not (pkg_dir / "notes.json").exists():
        print("  --   pulado: sem pacote em", pkg_dir)
        return None
    return package.load(pkg_dir, 48000)


def _sing(pkg, voice, on_tick=None, **player_opts):
    """Toca a musica inteira 8x mais rapido, sem placa de som, com 'voice' no
    lugar do microfone. Devolve as sessoes (duas, se for dupla)."""
    from engine.player import DemoPlayer
    from engine.session import PerformSession
    player = DemoPlayer(pkg.instrumental, voice, 48000, 480, speed=8, **player_opts)
    sessions = [PerformSession(pkg, player, 0.0, None, save=False)]
    if player.queue2 is not None:
        sessions.append(PerformSession(pkg, player, 0.0, None, save=False, source=player.queue2))
    for s in sessions:
        s.start()
    player.start(); player.play()
    while not player.finished.is_set():
        time.sleep(0.1)
        if on_tick:
            on_tick(sessions[0].snapshot())
    for s in sessions:
        s.drain()
    if on_tick:
        on_tick(sessions[0].snapshot())
    return sessions


def package_checks() -> None:
    """O que vem pronto no pacote: volume, tom, letra, vinhetas."""
    from engine import package
    pkg = _real_package("pacote da musica")
    if pkg is None:
        return
    pkg_dir = pkg.path
    # volume nivelado (shared/loudness.py): medidor na norma e ganho aplicado
    import loudness as _ld
    _sr = 48000
    _s = np.sin(2 * np.pi * 997 * np.arange(_sr * 3) / _sr)
    check("medidor de volume segue a norma (seno 997 Hz = -3,01 LUFS)",
          abs(_ld.integrated_lufs(np.c_[_s, 0 * _s], _sr) + 3.01) < 0.02)
    check("ganho nunca estoura o pico", _ld.gain_from({"lufs": -30.0, "peak": 0.9}) <= 0.97 / 0.9 + 1e-9
          and abs(_ld.gain_from({"lufs": -8.0, "peak": 1.0}) - 10 ** (-6 / 20)) < 1e-6)
    _m = _ld.cached(pkg_dir)
    check("musica tocada fica no volume alvo (loudness.json no pacote)",
          _m is not None and abs(pkg.gain - _ld.gain_from(_m)) < 1e-6,
          f"{_m and _m['lufs']} LUFS, ganho {pkg.gain:.2f}")
    # ajuste de tom (shared/keyshift.py): tom certo, mesmo tamanho, nota acompanha
    import keyshift as _ks
    _t = np.arange(_sr * 2) / _sr
    _y = _ks.pitch_shift(np.c_[0.5 * np.sin(2 * np.pi * 440 * _t)].astype(np.float32), 3)
    _Y = np.abs(np.fft.rfft(_y[_sr // 2: _sr // 2 + _sr, 0] * np.hanning(_sr)))
    _f = np.fft.rfftfreq(_sr, 1 / _sr)[int(np.argmax(_Y))]
    check("tom +3 sobe a frequencia certa sem mudar o tamanho",
          abs(_f - 440 * 2 ** (3 / 12)) < 1.5 and len(_y) == len(_t), f"{_f:.1f} Hz")
    import shutil as _sh, tempfile as _tf
    with _tf.TemporaryDirectory() as _td:
        _cp = Path(_td) / "pkg"
        _sh.copytree(pkg_dir, _cp, ignore=_sh.ignore_patterns("performance_*", "tom", "vocals.wav"))
        _k = package.load(_cp, 48000, semitones=-2)
        _same = len(_k.notes) == len(pkg.notes) and all(abs(a.midi - 2 - b.midi) < 1e-6
                                                       for a, b in zip(pkg.notes, _k.notes))
        check("tom -2: notas e referencia descem junto, audio do mesmo tamanho",
              _same and _k.semitones == -2 and len(_k.instrumental) == len(pkg.instrumental))
        check("tom guardado no pacote para a proxima vez",
              _ks.cache_path(_cp, "instrumental.wav", -2).exists())
    # deixa depois de solo longo
    from bridges.perform_bridge import solo_cues
    from scoring import Note as _N
    _cs = solo_cues([_N(1, 2, 60), _N(2.5, 3, 62), _N(14, 15, 64), _N(15.2, 16, 65)])
    check("deixa so depois de silencio longo (8 s)", _cs == [{"from": 3.0, "to": 14.0}], str(_cs))
    # vinheta do fim
    from engine import sfx as _sfx
    with _tf.TemporaryDirectory() as _td:
        _fs = _sfx.ensure(Path(_td))
        check("tres vinhetas geradas, sem arquivo de terceiros",
              all(p.exists() and p.stat().st_size > 10000 for p in _fs.values()))
    import soundfile as _sf
    with _tf.TemporaryDirectory() as _td:
        _x, _r = _sf.read(str(_sfx.ensure(Path(_td))["alto"]))
        _a = np.abs(_x).max(axis=1)
        _roll = _a[int(0.2 * _r):int((_sfx.ROLL_S - 0.05) * _r)]
        _first, _last = _roll[:len(_roll) // 4].max(), _roll[-len(_roll) // 4:].max()
        check("rufar cresce e o prato entra quando a nota trava",
              _last > _first * 2 and _a[int(_sfx.ROLL_S * _r):int((_sfx.ROLL_S + 0.1) * _r)].max() > _last,
              f"comeco {_first:.2f}, fim {_last:.2f}")
    check("vinheta pela faixa da nota", (_sfx.band(92), _sfx.band(60), _sfx.band(20)) == ("alto", "medio", "baixo"))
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


def perform_checks() -> None:
    """Execucao inteira sem placa de som: o 'cantor' e a voz original da musica."""
    pkg = _real_package("execucao (musica real, 8x mais rapido)")
    if pkg is None:
        return
    pkg_dir = pkg.path
    before = set(pkg_dir.glob("performance_*.json"))
    seen: list[int] = []
    s, = _sing(pkg, pkg.guide, lambda snap: seen.append(len(snap["judged"])))
    judged = sum(seen)
    r = s.final()
    check("todas as notas julgadas ao vivo", judged == len(pkg.notes), f"{judged}/{len(pkg.notes)}")
    check("nota final calculada", 0 < r["total"] <= 100, f"total {r['total']}")
    check("clock alinhado (sem deslocamento)", abs(r["time_offset"]) <= 0.03, f"{r['time_offset']:+.2f} s")
    check("sem erro de oitava", r["octave_offset"] == 0)
    check("voz original nao e confundida com caixa", r["heard_speaker"] is False, f"vazamento {r['bleed']}")
    check("altura do instrumental no pacote", pkg.playback_midi is not None
          and (pkg_dir / "playback_pitch.npy").exists())
    check("voz original passa no detector pela nota",
          r["bleed_pitch"]["excess"] < 0.15 and not r["bleed_warned"],
          f"excesso {r['bleed_pitch']['excess']} (limite 0,15), sem aviso ao vivo")
    # pelo caminho do microfone o detector ve os ataques com um pouco de erro;
    # com a regra de antes de 22/12/2026 esta mesma cantoria tirava 46
    check("cantar igual ao original pelo microfone vai bem no ritmo", r["timing"] > 65, f"ritmo {r['timing']}, total {r['total']}")
    check("demonstracao nao grava arquivo", set(pkg_dir.glob("performance_*.json")) == before)


def speaker_checks() -> None:
    """Microfone ouvindo a caixa: o "cantor" e o proprio instrumental tocando.
    O volume do forro quase nao varia, por isso o detector por volume nao
    basta; o detector pela nota precisa marcar a nota e avisar durante a musica."""
    pkg = _real_package("microfone ouvindo a caixa de som")
    if pkg is None:
        return
    warns: list[bool] = []
    s2, = _sing(pkg, pkg.instrumental * 0.3, lambda snap: warns.append(snap["bleedWarn"]))
    warned = any(warns)
    r2 = s2.final()
    check("caixa no microfone e percebida pela nota",
          r2["heard_speaker"] and r2["bleed_pitch"]["excess"] >= 0.15,
          f"excesso {r2['bleed_pitch']['excess']}, volume {r2['bleed']}")
    check("aviso ao vivo de caixa no microfone", warned)


def duet_checks() -> None:
    """Dupla: a voz original se reveza entre os dois microfones a cada 10 s, e
    cada microfone tambem capta o colega a -20 dB (dois headsets na sala)."""
    from engine.session import drop_crosstalk
    from scoring import score_performance
    pkg = _real_package("dupla")
    if pkg is None:
        return
    sa, sb = _sing(pkg, pkg.guide, duet=True)
    r = {"total": score_performance(pkg.notes, pkg.reference, pkg.reference, sa.cfg).total}   # quem canta tudo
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
    check("ranking por melhor nota; a recusada por um notebook antigo fica fora",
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
    check("posicao dita ao convidado e o lugar na espera",
          r["place"] == len([q for q in lib.queue() if q["state"] in ("waiting", "ready")]), str(r))
    code, mine = call(f"/api/mine?s={tok}&name=duda")
    check("minha fila mostra quantos antes", code == 200 and mine and mine[0]["ahead"] >= 1)
    # desistir do proprio pedido, e saber que a vez chegou (22/12/2026)
    _gone = []
    gs.on_withdraw = lambda *a: _gone.append(a)
    code, _r2 = call("/api/queue", {"s": tok, "name": "Rita", "song_id": sid, "partner": "Rui"})
    _out = [call("/api/withdraw", {"s": tok, "name": n, "id": _r2["id"]})[0] for n in ("Duda", "rui", "Rita")]
    check("so quem pediu (ou a dupla) desiste, uma vez, e a TV fica sabendo",
          _out == [400, 200, 400] and len(_gone) == 1 and _gone[0][0] == "rui"
          and all(q["id"] != _r2["id"] for q in lib.queue()), f"{_out} {_gone}")
    gs.on_withdraw = None
    _nx = lib.next_item()
    code, _m = call(f"/api/mine?s={tok}&name={_nx['singer']}")
    check("o celular sabe quem e a proxima pessoa",
          [q["id"] for q in _m if q["next"]] == [_nx["id"]] and not any(q["next"] for q in call(f"/api/mine?s={tok}&name=duda")[1]))
    lib.start_singing(item_id=_nx["id"])
    check("quem ja esta no microfone nao sai pelo celular",
          call("/api/withdraw", {"s": tok, "name": _nx["singer"], "id": _nx["id"]})[0] == 400
          and lib.party_queue()["now"]["id"] == _nx["id"])
    lib.set_queue_state(_nx["id"], "waiting")
    # fila da festa (11/12/2026): cantando agora, proximos e historico
    _first = lib.next_item()
    lib.start_singing(item_id=_first["id"])
    code, party = call(f"/api/party?s={tok}")
    check("fila da festa no celular mostra quem canta agora e os proximos",
          code == 200 and party["now"] and party["now"]["id"] == _first["id"]
          and all(q["id"] != _first["id"] for q in party["next"]) and party["next"][0]["ahead"] == 0)
    lib.start_singing("Zeca", sid)               # cantar agora pela biblioteca
    pq = lib.party_queue()
    check("cantar pela biblioteca entra na fila e encerra quem estava cantando",
          pq["now"]["singer"] == "Zeca" and pq["done"] and pq["done"][0]["id"] == _first["id"])
    _duda = next(q for q in lib.queue() if q["singer"] == "Duda")
    lib.start_singing("duda", sid)               # o pedido da propria pessoa vira "cantando"
    pq = lib.party_queue()
    check("cantar pela biblioteca usa o pedido que ja estava na fila",
          pq["now"]["id"] == _duda["id"] and pq["done"][0]["singer"] == "Zeca")
    _left = len(pq["next"])
    check("limpar historico tira so quem ja cantou",
          lib.clear_history() >= 2 and not lib.party_queue()["done"]
          and len(lib.party_queue()["next"]) == _left and lib.party_queue()["now"]["id"] == _duda["id"])
    lib.set_queue_state(_duda["id"], "done")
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
    rk = rk["rows"] if code == 200 else []
    check("convidado ve o ranking, com a foto de quem tem",
          code == 200 and [(r["pos"], r["name"], r["photo"]) for r in rk][:1] == [(1, "Ana", True)],
          f"{len(rk) if code == 200 else code} pessoa(s)")
    # foto na fila (12/12/2026): o celular sabe quem tem foto; a TV e avisada do pedido
    _seen = []
    gs.on_enqueue = _seen.append
    code, _r = call("/api/queue", {"s": tok, "name": "Ana", "song_id": sid})
    gs.on_enqueue = None
    code, party = call(f"/api/party?s={tok}")
    _ana = [q for q in party["next"] if q["singer"] == "Ana"]
    check("fila do celular diz quem tem foto",
          code == 200 and _ana and _ana[-1]["photo"] is True
          and all(q["photo"] is False for q in party["next"] if q["singer"] != "Ana"), str(_ana[-1:]))
    check("pedido do celular avisa a TV", len(_seen) == 1 and _seen[0]["id"] == _r["id"], str(_seen))
    photos.delete("Ana")
    # controle remoto (14/12/2026): so com PIN; comando chega ao app
    class _FakeRemote:
        def __init__(self): self.cmds = []
        def unlock(self, pin, who): return (pin == "2468", "" if pin == "2468" else "PIN errado")
        def command(self, cmd, arg): self.cmds.append((cmd, arg))
        def state(self): return {"screen": "library", "state": "empty"}
    _fr = _FakeRemote()
    gs.remote = _fr
    code, _r = call("/api/remote", {"s": tok, "t": "inventado", "cmd": "next"})
    check("controle sem PIN recusado", code == 401 and not _fr.cmds, str(code))
    code, _r = call("/api/remote/unlock", {"s": tok, "pin": "1111"})
    check("controle com PIN errado recusado", code == 403, str(code))
    code, _r = call("/api/remote/unlock", {"s": "ERRADO", "pin": "2468"})
    check("controle com codigo da festa errado recusado", code == 403, str(code))
    code, _u = call("/api/remote/unlock", {"s": tok, "pin": "2468"})
    _t = _u.get("t") if code == 200 else ""
    code, _r = call("/api/remote", {"s": tok, "t": _t, "cmd": "screen", "arg": {"key": "ranking"}})
    code2, _st = call(f"/api/remote/state?s={tok}&t={_t}")
    check("controle liberado pelo PIN manda comando e le o estado da TV",
          code == 200 and _fr.cmds == [("screen", {"key": "ranking"})] and code2 == 200 and _st["screen"] == "library",
          f"{_fr.cmds} {code2}")
    # zerar o ranking pela pagina do QR: o _Remote de verdade, PIN toda vez
    from bridges.app_bridge import _Remote
    class _Sig:
        def __init__(self): self.got = []
        def emit(self, *a): self.got.append(a)
    class _Pin:
        def check(self, pin, who=""): return (pin == "2468", "" if pin == "2468" else "PIN errado")
    class _FakeApp: pass
    _fa = _FakeApp(); _fa.pin = _Pin(); _fa.lib = gs.lib; _fa._rankReset = _Sig()
    _fa._perform = _FakeApp(); _fa._perform.difficulty = "medio"
    gs.remote = _Remote(_fa)
    _before = len(gs.lib.ranking(session_only=False, limit=1000))
    code, _r = call("/api/ranking/reset", {"s": tok, "pin": "1111"})
    check("zerar ranking com PIN errado recusado e nada some",
          code == 403 and len(gs.lib.ranking(session_only=False, limit=1000)) == _before and not _fa._rankReset.got,
          f"{code} antes {_before}")
    code, _r = call("/api/ranking/reset", {"s": "ERRADO", "pin": "2468"})
    check("zerar ranking com codigo da festa errado recusado", code == 403, str(code))
    code, _r = call("/api/ranking/reset", {"s": tok, "pin": "2468"})
    _all = call(f"/api/ranking?s={tok}&all=1")[1]["rows"]
    check("zerar ranking pelo celular com PIN limpa festa e geral e avisa a TV",
          code == 200 and _before > 0 and _all == [] and call(f"/api/ranking?s={tok}")[1]["rows"] == [] and _fa._rankReset.got,
          f"{code} antes {_before} depois {len(_all)} {_r}")
    # aba Mixagem do controle: barras de mic e audio, com os limites da TV
    _fa._remoteRaw = _Sig()
    _Remote(_fa).command("mix", {"name": "music", "value": 0.5})
    _Remote(_fa).command("rm -rf", {})
    check("comando de mixagem passa pelo controle; comando estranho nao",
          len(_fa._remoteRaw.got) == 1 and _fa._remoteRaw.got[0][0] == "mix", str(_fa._remoteRaw.got))
    from bridges.app_bridge import AppBridge
    class _Perf:
        monitorOn, monitorVolume, echoAmount, tuneAmount, boostOn = False, 1.0, 0.0, 0.0, False
        def setMonitorOn(self, v): self.monitorOn = v
        def setMonitorVolume(self, v): self.monitorVolume = v
        def setEchoAmount(self, v): self.echoAmount = v
        def setTuneAmount(self, v): self.tuneAmount = v
        def setBoostOn(self, v): self.boostOn = v
    class _Aud:
        rmsGate, latencyOffsetMs, totalLatencyMs = 0.003, 0.0, 120.0
        def setGate(self, v): self.rmsGate = v
        def setLatencyOffset(self, v): self.latencyOffsetMs = v
    class _Mx:
        MIX_RANGES, MIX_SWITCHES = AppBridge.MIX_RANGES, AppBridge.MIX_SWITCHES
        instrumentalVolume, guideVolume, previewVolume, previewEnabled = 0.8, 0.0, 0.5, True
        def setMix(self, i, g): self.instrumentalVolume, self.guideVolume = i, g
        def setPreviewVolume(self, v): self.previewVolume = v
        def setPreviewEnabled(self, v): self.previewEnabled = v
    _mx = _Mx(); _mx._perform = _Perf(); _mx._audio = _Aud()
    for _n, _v in [("music", 0.5), ("guide", 9), ("monitor", 1.5), ("echo", 0.3), ("tune", -2),
                   ("gate", -40), ("latency", 33), ("preview", 0.2), ("previewOn", False),
                   ("boostOn", True), ("inventada", 1), ("music", "abc"), ("music", float("nan"))]:
        AppBridge._remote_mix(_mx, {"name": _n, "value": _v})
    _ms = AppBridge._mix_state(_mx)
    check("mixagem pelo celular aplica as barras com os limites da TV",
          _ms["music"] == 0.5 and _ms["guide"] == 1.0 and _ms["monitorOn"] and _ms["monitor"] == 1.5
          and _ms["echo"] == 0.3 and _ms["tune"] == 0.0 and _ms["gate"] == -40.0 and _ms["latency"] == 35
          and _ms["preview"] == 0.2 and _ms["previewOn"] is False and _ms["boostOn"] is True, str(_ms))
    AppBridge._remote_mix(_mx, {"name": "monitorOn", "value": False})
    check("mixagem desliga o retorno do microfone", AppBridge._mix_state(_mx)["monitorOn"] is False)
    gs.remote = None
    check("ranking com codigo errado recusado", call("/api/ranking?s=ERRADO")[0] == 403)
    code, _r = call("/api/photo", {"s": tok, "name": "Duda", "data": ""})
    check("convidado remove a propria foto", code == 200 and photos.path("Duda") is None)
    # busca e download pelo celular: so bibliotecas abertas, sem aprovacao, com limites
    from engine.open_library import GuestFetcher, OpenDownloader, PER_GUEST
    check("celular busca so no YouTube", [pv.name for pv in OpenDownloader("", "http://localhost:8090").reg.searchable()] == ["youtube"])
    check("celular sem endereco da API nao busca", OpenDownloader("").reg.searchable() == [])

    class _FakeDL:
        def __init__(self):
            self.c = {f"ia:{i}": type("C", (), {"title": f"Faixa {i}", "artist": "Domínio"})() for i in range(6)}
        def sources(self): return ["Internet Archive"]
        def search(self, q):
            return [{"key": k, "title": c.title, "artist": c.artist, "duration": 120, "license": "domínio público",
                     "source": "Internet Archive", "format": "MP3", "allowed": True} for k, c in self.c.items()], []
        def candidate(self, k): return self.c.get(k)
        def download(self, k):
            time.sleep(0.05)
            return Path(f"{k.replace(':', '_')}.mp3"), "Domínio", self.c[k].title
    delivered = []
    gs.fetcher = GuestFetcher(_FakeDL(), delivered.append, is_ready=lambda stem: stem == "ia_1")
    check("busca na internet com codigo errado recusada", call("/api/find?s=ERRADO&q=xx")[0] == 403)
    code, f = call(f"/api/find?s={tok}&q=faixa")
    check("convidado busca em biblioteca aberta", code == 200 and len(f["results"]) == 6 and f["sources"] == ["Internet Archive"])
    check("baixar sem nome recusado", call("/api/fetch", {"s": tok, "key": "ia:0", "name": ""})[0] == 400)
    code, j = call("/api/fetch", {"s": tok, "key": "ia:0", "name": "Duda"})
    for _ in range(50):
        if delivered:
            break
        time.sleep(0.05)
    time.sleep(0.1)
    code2, jobs = call(f"/api/fetches?s={tok}&name=duda")
    check("convidado baixa direto e a musica vai para o preparo",
          code == 200 and len(delivered) == 1 and jobs and jobs[0]["state"] == "preparing", f"{jobs}")
    call("/api/fetch", {"s": tok, "key": "ia:0", "name": "Eva"})
    check("mesma musica pedida duas vezes baixa uma so", len(delivered) == 1)
    for i in (1, 2):
        call("/api/fetch", {"s": tok, "key": f"ia:{i}", "name": "Duda"})
        time.sleep(0.15)
    _st = {j["key"]: j["state"] for j in call(f"/api/fetches?s={tok}&name=duda")[1]}
    check("download vira 'pronta' quando a musica entra na lista", _st.get("ia:1") == "ready" and _st.get("ia:0") == "preparing", f"{_st}")
    code, r = call("/api/fetch", {"s": tok, "key": "ia:3", "name": "duda"})
    check(f"limite de {PER_GUEST} por pessoa", code == 400 and "limite" in r, r[:80])
    gs.fetcher.enabled = False
    code, r = call("/api/fetch", {"s": tok, "key": "ia:4", "name": "Gil"})
    check("anfitriao desliga os downloads pelo celular", code == 400 and "desligou" in r)
    gs.fetcher = None
    _resp = urllib.request.urlopen(urllib.request.Request(base + "/?s=" + tok, headers={"Accept-Encoding": "gzip"}), timeout=5)
    _wire = _resp.read()
    import gzip as _gz
    page = _gz.decompress(_wire) if _resp.headers.get("Content-Encoding") == "gzip" else _wire
    check("pagina leve", len(_wire) < 30_000 and b"<html" in page and b"http" not in page.split(b"<script>")[0].replace(b"http-equiv", b""),
          f"{len(_wire)} bytes pela rede ({len(page)} descomprimida), sem dependencia externa")
    # cada aba fechada e o menu de baixo fora de todas (senao ele some junto)
    import re as _re
    _html = page.decode("utf-8").split("<script>")[0]
    _bad = [t for t in ("section", "div", "details", "form", "nav")
            if len(_re.findall(r"<%s[\s>]" % t, _html)) != _html.count("</%s>" % t)]
    _nav = _html.find('<nav id="nav"')
    check("pagina com abas fechadas e menu fora delas",
          not _bad and _nav > 0 and _html.rfind("<section", 0, _nav) < _html.rfind("</section>", 0, _nav), str(_bad))
    # o script da pagina precisa ao menos compilar (14/12/2026: nome repetido derrubava a pagina toda)
    # nome declarado duas vezes no nivel de cima do script e erro de sintaxe que
    # derruba a pagina inteira (nao ha Node aqui, e o motor JS do Qt nao le
    # toda a sintaxe moderna; confere direto esse caso)
    import re as _re
    _js = page.decode("utf-8").split("<script>")[1].split("</script>")[0]
    _names = _re.findall(r"^(?:async\s+)?(?:const|let|var|function|class)\s+([A-Za-z_$][\w$]*)", _js, _re.M)
    _dups = sorted({n for n in _names if _names.count(n) > 1})
    check("script da pagina dos convidados sem nome declarado duas vezes", not _dups and len(_names) > 20,
          f"{len(_names)} nomes" + (f", repetidos: {_dups}" if _dups else ""))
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

    # -- youtube pela API Go: busca, download com origem, erro vira aviso
    from providers import youtube as yt
    from providers import net as pnet
    yt_resp: dict = {}

    def yt_json(url, params=None, **kw):
        r = yt_resp[url.rsplit("/", 1)[-1]]
        if isinstance(r, Exception):
            raise r
        return r

    def yt_download(url, dest, timeout=600):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"ID3")
        return dest

    real_yt = pnet.get_json, pnet.download
    pnet.get_json, pnet.download = yt_json, yt_download
    with tempfile.TemporaryDirectory() as td:
        old_inbox = downloader.INBOX
        downloader.INBOX = Path(td)
        try:
            dl = downloader.Downloader()
            check("youtube fora das fontes sem endereco da API", "YouTube" not in dl.sources(), str(dl.sources()))
            dl.set_youtube("http://localhost:8090")
            check("youtube entra nas fontes com o endereco", "YouTube" in dl.sources(), str(dl.sources()))
            dl.reg._providers = {"youtube": dl.reg.get("youtube"), "internet_archive": Fonte("internet_archive")}
            yt_resp["search"] = {"error": False, "results": [
                {"id": "Ym2TACMyQ_Y", "channel": "Love Lyrice", "title": "Imagine Dragons - Believer (Lyrics)",
                 "full_link": "https://youtube.com/watch?v=Ym2TACMyQ_Y", "duracao": "00:03:25"}]}
            yt_resp["convert"] = {"error": False, "file": "/download/Believer.mp3"}
            res, errs = dl.search("believer")
            ytr = [r for r in res if r["source"] == "YouTube"]
            check("busca no youtube junto com as outras fontes",
                  len(ytr) == 1 and ytr[0]["allowed"] and not errs, f"{len(res)} {errs}")
            path, _, _ = dl.download(ytr[0]["key"])
            info = preparer.source_info(path)
            check("mp3 do youtube vai para musicas/ com origem e licenca",
                  path.name == "Imagine Dragons - Believer.mp3" and info.get("provider") == "youtube"
                  and info.get("license") == yt.LICENSE_UNKNOWN, f"{path.name} {info}")
            yt_resp["search"] = pnet.NetError("conexao recusada")
            res, errs = dl.search("believer")
            check("youtube fora do ar vira aviso e a outra fonte responde",
                  len(res) == 2 and len(errs) == 1 and errs[0].startswith("YouTube:"), f"{len(res)} {errs}")
        finally:
            downloader.INBOX = old_inbox
            pnet.get_json, pnet.download = real_yt
    _ = _json


def pin_trash_checks() -> None:
    """PIN e remocao para a lixeira, em pastas temporarias."""
    import shutil
    import tempfile
    from engine import library as libmod
    from engine import pin as pinmod
    from engine.pin import PinGuard
    print("\nremover musica com PIN")
    # PIN padrao so do teste: o desta instalacao fica fora do git, e numa
    # copia limpa do projeto (sem ele) estas verificacoes falhavam
    real_default, fake_dir = pinmod.DEFAULT_FILE, tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    pinmod.DEFAULT_FILE = Path(fake_dir.name) / "pin.json"
    pinmod.DEFAULT_FILE.write_text(json.dumps({"salt": "teste", "hash": pinmod._digest("8642", "teste")}), encoding="utf-8")

    class Store:
        def __init__(self): self.d = {}
        def last(self, k, default=None): return self.d.get(k, default)
        def set_last(self, **kv): self.d.update(kv)

    st = Store()
    g = PinGuard(st)
    check("PIN errado recusado", g.check("0000") == (False, "PIN errado"))
    check("PIN padrao aceito", g.check("8642")[0])
    ok, _ = g.change("1111", "4321")
    check("troca exige o PIN atual", not ok)
    ok, _ = g.change("8642", "4321")
    check("PIN trocado vale no lugar do padrao", ok and g.check("4321")[0] and not g.check("8642")[0])
    g2 = PinGuard(Store())
    g2.store.set_last(pin=None)
    for _ in range(5):
        g2.check("9999")
    check("5 erros bloqueiam por um tempo", g2.locked_for() > 50 and not g2.check("9999")[0])
    # 23/12/2026: um celular errando trancava o PIN da festa inteira, e campo vazio contava
    g3 = PinGuard(Store())
    empty = {g3.check(v, "10.0.0.5") for v in ("", "  ") for _ in range(6)}
    check("campo vazio pede o PIN e nao conta como erro", empty == {(False, "Digite o PIN")} and g3.check("8642", "10.0.0.5")[0], str(empty))
    for _ in range(5):
        g3.check("9999", "10.0.0.5")
    got = [g3.check("8642", "10.0.0.5")[0], g3.check("8642", "10.0.0.6")[0], g3.check("8642")[0]]
    check("quem erra 5 vezes tranca so o proprio celular", got == [False, True, True], str(got))
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(8) as ex:
        said = [m for _, m in ex.map(lambda i: g3.check("9999", "10.0.0.7"), range(16))]
    check("tentativas juntas do mesmo celular nao passam do limite", sum("errado" in m for m in said) == 5, str(sorted(set(said))))
    pinmod.DEFAULT_FILE = real_default
    pin = os.environ.get("KARAOKE_TEST_PIN", "")
    if pin:                                # so quando quem roda informa o PIN desta maquina
        check("PIN desta instalacao aceito", PinGuard(Store()).check(pin)[0])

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
            r = lib.rename_song(sid, "  Nome   Novo ", "Banda X")
            meta = json.loads((pkg / "meta.json").read_text(encoding="utf-8"))
            check("renomear grava no banco e no pacote",
                  r["title"] == "Nome Novo" and lib.song(sid)["title"] == "Nome Novo"
                  and lib.song(sid)["artist"] == "Banda X" and meta["title"] == "Nome Novo"
                  and meta.get("name_locked") is True and meta["source"] == "teste.mp3", f"{meta}")
            lib.scan()
            check("nome novo continua depois de atualizar a biblioteca",
                  [x["title"] for x in lib.songs()] == ["Nome Novo"])
            try:
                lib.rename_song(sid, "   ")
                check("nome vazio recusado", False)
            except ValueError:
                check("nome vazio recusado", True)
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


def data_checks() -> None:
    """Dados que nao podem se perder nem se misturar: copia do banco, ranking da
    festa, letra colada, pasta de cada musica e nomes digitados por convidados."""
    import re as _re
    import shutil
    import sqlite3
    import tempfile
    from PySide6.QtQml import QJSEngine
    from engine import preparer as prepmod
    from engine.library import Library, clean_name
    qt_app()
    print("\ndados: copia do banco, ranking da festa, letra colada, nomes")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        lib = Library(td / "k.db", roots=[])
        a, _ = lib.db.upsert_song(title="Antiga", content_hash="A", playable=1)
        b, _ = lib.db.upsert_song(title="De hoje", content_hash="B", playable=1)

        # a nota precisa estar no karaoke.db, nao so no -wal
        lib.save_performance(a, "Ana", {"total": 95.0, "version": 1, "difficulty": "muito_facil"})
        shutil.copy2(td / "k.db", td / "so-o-db.db")
        c = sqlite3.connect(td / "so-o-db.db")
        n = c.execute("SELECT COUNT(*) FROM performances").fetchone()[0]
        c.close()
        check("nota ja esta no arquivo principal do banco", n == 1, f"{n} nota(s) copiando so o .db")

        bk = lib.backup_daily()
        c = sqlite3.connect(bk)
        got = (c.execute("PRAGMA integrity_check").fetchone()[0], c.execute("SELECT COUNT(*) FROM performances").fetchone()[0])
        c.close()
        check("copia do banco do dia, integra e com as notas", got == ("ok", 1), f"{bk.name} {got}")
        check("uma copia por dia", lib.backup_daily() is None)
        mine = bk.parent / "guardar.db"
        mine.write_bytes(b"x")
        for d in range(1, 15):
            (bk.parent / f"karaoke-2020-01-{d:02d}.db").write_bytes(b"x")
        bk.unlink()
        lib.backup_daily()
        left = sorted(p.name for p in bk.parent.glob("karaoke-*.db"))
        check("guarda as 10 ultimas copias e nao mexe em outros arquivos",
              len(left) == 10 and left[-1] == bk.name and left[0] == "karaoke-2020-01-06.db" and mine.exists(), str(left[:2]))

        # "Esta festa": musica e nivel ao lado da nota sao os desta festa
        lib.db.run("UPDATE performances SET started_at=1000")
        lib.new_session()
        lib.save_performance(b, "Ana", {"total": 40.0, "version": 1, "difficulty": "medio"})
        r = lib.ranking(session_only=True)[0]
        check("ranking da festa mostra a musica e o nivel desta festa",
              (r["best"], r["song"], r["difficulty"], r["runs"]) == (40.0, "De hoje", "medio", 1), str(r))
        r = lib.ranking()[0]
        check("ranking geral continua com a melhor de todas",
              (r["best"], r["song"], r["difficulty"], r["runs"]) == (95.0, "Antiga", "muito_facil", 2), str(r))

        # nomes
        lib.enqueue("  Nome   " + "x" * 500, b, partner="y" * 500)
        q = lib.queue()[0]
        check("nome comprido cabe na tela", len(q["singer"]) == 40 and len(q["partner"]) == 40 and clean_name(" a  b ") == "a b",
              f"{len(q['singer'])} letras")

        # letra colada: termina, e o arquivo temporario some
        fake = td / "letra_falsa.py"
        fake.write_text("import sys, pathlib\np = pathlib.Path(sys.argv[sys.argv.index('--text') + 1])\n"
                        "print('letra', len(p.read_text(encoding='utf-8').splitlines()), 'linhas em', p)\n"
                        "pathlib.Path(sys.argv[1], 'recebida.txt').write_text(str(p) + '\\n' + p.read_text(encoding='utf-8'), encoding='utf-8')\n",
                        encoding="utf-8")
        old = prepmod.SERVER_PY, prepmod.LYRICS, prepmod.OUT_ROOT
        prepmod.SERVER_PY, prepmod.LYRICS, prepmod.OUT_ROOT = Path(sys.executable), fake, td / "pacotes"
        try:
            pr = prepmod.Preparer(on_change=lambda: None)
            pr.redo_lyrics(td, "letra:1", "primeira linha\nsegunda linha com acento é")
            t0 = time.time()
            while pr.jobs["letra:1"]["state"] in ("pending", "running") and time.time() - t0 < 20:
                time.sleep(0.05)
            rec = (td / "recebida.txt").read_text(encoding="utf-8").split("\n", 1) if (td / "recebida.txt").exists() else ["", ""]
            check("letra colada pela pessoa termina de verdade", pr.jobs["letra:1"]["state"] == "done"
                  and rec[1].splitlines() == ["primeira linha", "segunda linha com acento é"], str(pr.jobs["letra:1"]))
            check("letra colada nao deixa arquivo no TEMP", rec[0] != "" and not Path(rec[0]).exists())

            # pasta do pacote: uma por musica, mesmo com nomes que caem no mesmo lugar
            def made(src: str) -> Path:
                d = prepmod.package_dir(Path(src))
                d.mkdir(parents=True, exist_ok=True)
                (d / "reference.npz").write_bytes(b"x")
                (d / "meta.json").write_text(json.dumps({"source": Path(src).name}), encoding="utf-8")
                return d
            long = "banda-muito-conhecida-nome-da-musica-bem-comprido-ao-vivo-em-algum-lugar"
            d1, d2, d3, d4 = made(long + "-parte-1.mp3"), made(long + "-parte-2.mp3"), made("夜に駆ける.mp3"), made("紅蓮華.mp3")
            check("duas musicas nunca dividem a mesma pasta", len({d1, d2, d3, d4}) == 4, f"{d1.name[-12:]} {d2.name[-12:]} {d3.name} {d4.name}")
            check("preparar de novo usa a mesma pasta", prepmod.package_dir(Path(long + "-parte-2.mp3")) == d2)
        finally:
            prepmod.SERVER_PY, prepmod.LYRICS, prepmod.OUT_ROOT = old
        lib.db.close()

    # nome de convidado e texto, nunca comando nem marcacao
    here = Path(__file__).resolve().parent
    js = (here / "web" / "index.html").read_text(encoding="utf-8")
    src = "\n".join(_re.findall(r"^(?:const ESC = .*|function esc\(.*)$", js, _re.M)).replace("const ", "var ")
    eng = QJSEngine()
    eng.evaluate(src)
    evil = '"><img src=x onerror=alert(1)>\'&'
    out = eng.evaluate("esc(" + json.dumps(evil) + ")").toString()
    check("pagina do celular escapa aspas e sinais no nome", not set(out) & set("<>\"'") and "&quot;" in out and "&#39;" in out, out[:60])
    bad = []
    for f in sorted(here.glob("qml/**/*.qml")):
        L = f.read_text(encoding="utf-8").splitlines()
        for i, l in enumerate(L):
            m = _re.search(r"\btext:\s*(.*)$", l)
            if not m or not _re.search(r"\.(singer2?|partner|title|artist|song|name)\b", m.group(1)):
                continue
            ind = len(l) - len(l.lstrip())
            block = l                       # Text { ... } numa linha so
            if l.lstrip().startswith("text:"):
                top = next(j for j in range(i, -1, -1) if len(L[j]) - len(L[j].lstrip()) < ind and L[j].strip())
                end = next(j for j in range(i, len(L)) if len(L[j]) - len(L[j].lstrip()) < ind and L[j].strip())
                block = "\n".join(L[top:end])
            if _re.search(r"\bText \{", block.split("\n")[0]) and "Text.PlainText" not in block and f.stem != "PlaceholderScreen":
                bad.append(f"{f.name}:{i + 1}")
    check("nomes e titulos na TV sao texto puro", not bad, ", ".join(bad[:6]))


def _mini_package(d: Path, title: str, seconds: float = 3.0) -> Path:
    """Pacote pequeno com tudo o que o app exige, para testes que nao sao de som."""
    import soundfile as sf
    sr, n = 44100, int(seconds * 100)
    d.mkdir(parents=True)
    x = 0.2 * np.sin(2 * np.pi * 220 * np.arange(int(sr * seconds)) / sr)
    for name in ("instrumental.wav", "vocals.wav"):
        sf.write(str(d / name), np.column_stack([x, x]), sr, subtype="FLOAT")
    np.savez(d / "reference.npz", hop=0.01, midi=np.full(n, 57.0), rms=np.full(n, 0.1))
    (d / "notes.json").write_text(json.dumps([{"start": 0.0, "end": seconds, "midi": 57.0}]), encoding="utf-8")
    (d / "meta.json").write_text(json.dumps({"source": d.name + ".mp3", "title": title, "artist": "Teste"}), encoding="utf-8")
    (d / "lyrics.json").write_text(json.dumps({"lines": [], "pad": "x" * 5000}), encoding="utf-8")
    return d


class _Api:
    """O servidor de verdade (karaoke-server/api.py) numa thread, para ligar e
    desligar no meio do teste como se a internet caisse."""

    def __init__(self, app_factory, port: int) -> None:
        self.factory, self.port, self.loop = app_factory, port, None

    def up(self) -> None:
        import asyncio
        import threading
        from aiohttp import web
        ready = threading.Event()

        def run() -> None:
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            runner = web.AppRunner(self.factory(), access_log=None, shutdown_timeout=0.2)
            self.loop.run_until_complete(runner.setup())
            self.loop.run_until_complete(web.TCPSite(runner, "127.0.0.1", self.port).start())
            ready.set()
            self.loop.run_forever()
            self.loop.run_until_complete(runner.cleanup())
            self.loop.close()
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        ready.wait(5)

    def down(self) -> None:
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(5)


def ranking_checks() -> None:
    """Ranking que nao mistura niveis, e tela que cabe com muitas musicas."""
    import tempfile
    from engine.library import Library
    print("\nranking por nivel")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        lib = Library(Path(td) / "k.db", roots=[])
        ids = [lib.db.upsert_song(title=f"Musica de nome comprido {i}", artist="A", content_hash=f"h{i}", playable=1)[0]
               for i in range(45)]
        for i, sid in enumerate(ids):
            lib.save_performance(sid, "Ana", {"total": 90.0 - i, "difficulty": "muito_facil", "version": 2})
        only = lib.levels_sung(True)
        lib.save_performance(ids[0], "Bia", {"total": 58.0, "difficulty": "muito_dificil", "version": 2})
        lib.save_performance(ids[1], "Ana", {"total": 40.0, "difficulty": "muito_dificil", "version": 2})
        hard = [(r["name"], r["best"], r["difficulty"]) for r in lib.ranking(session_only=True, difficulty="muito_dificil")]
        check("ranking separa os niveis (90 no muito facil nao passa 58 no muito dificil)",
              only == ["muito_facil"] and lib.levels_sung(True) == ["muito_facil", "muito_dificil"]
              and hard == [("Bia", 58.0, "muito_dificil"), ("Ana", 40.0, "muito_dificil")]
              and lib.rank_of("Bia", True, "muito_dificil") == (1, 2) and lib.rank_of("Bia") == (2, 2), str(hard))
        pid = lib.save_performance(ids[2], "Caio", {"total": 1.0, "difficulty": "facil", "version": 2, "transpose": -2})
        check("o tom em que a pessoa cantou fica no historico",
              lib.db.one("SELECT transpose t FROM performances WHERE id=?", pid)["t"] == -2)
        lib.db.run("DELETE FROM performances WHERE id=?", pid)
        got = _open_app(Path(td), """
screen("ranking")
rk, chips = find("rankingScreen"), find("levelChips")
both = [r["name"] for r in val(rk, "rows")], rk.property("levelShown")
rk.setProperty("level", ""); spin(0.1)
mixed = [r["name"] for r in val(rk, "rows")]
rk.setProperty("tab", 1); spin(0.3)
for w, h in ((1280, 720), (1920, 1080)):
    win.setWidth(w); win.setHeight(h); spin(0.3)
    p = find("podium"); low = p.mapToScene(QPointF(0, p.height())).y()     # ja com a escala da tela
    print("R", w, chips.property("visible"), p.property("visible"), round(find("songPick").property("height")), round(low), round(win.property("height")))
print("R", both, mixed)
""", db=Path(td) / "k.db", settings={"difficulty": "muito_dificil"})
    rows = [ln[2:].split() for ln in got if ln.startswith("R 1")]
    check("tela do ranking abre no nivel em uso e mostra a escolha de nivel",
          any("(['Bia', 'Ana'], 'muito_dificil') ['Ana', 'Bia']" in ln for ln in got), str(got[-1:]))
    check("com 45 musicas o podio continua inteiro na tela",
          len(rows) == 2 and all(r[1:3] == ["True", "True"] and int(r[4]) <= int(r[5]) for r in rows), str(rows))


def party_checks() -> None:
    """Ajustes para a festa (22/12/2026): caixa de som marca a nota em vez de tirar do
    ranking, texto apagado que da para ler, e o tecnico fora do caminho de quem canta."""
    import re
    import tempfile
    import urllib.request
    from engine.guest_server import GuestServer
    from engine.library import Library
    print("\najustes para a festa")
    here = Path(__file__).resolve().parent

    def light(color: str) -> float:                       # luminancia, WCAG 2
        c = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = (v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    theme = dict(re.findall(r'color (\w+):\s+"(#[0-9A-Fa-f]{6})"', (here / "qml/theme/Theme.qml").read_text(encoding="utf-8")))
    ratios = {bg: round((light(theme["textMuted"]) + 0.05) / (light(theme[bg]) + 0.05), 1) for bg in ("bgDeep", "bgSurface", "bgElevated")}
    check("texto apagado com contraste de leitura na TV, e a mesma cor no celular",
          min(ratios.values()) >= 4.5 and f"--t3: {theme['textMuted']};" in (here / "web/index.html").read_text(encoding="utf-8"), str(ratios))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        lib = Library(td / "k.db", roots=[])
        sid, mute = (lib.db.upsert_song(title=t, artist="A", content_hash=t)[0] for t in ("Com letra", "So instrumental"))
        lib.db.mark_song(sid, playable=1, has_lyrics=1)
        lib.db.mark_song(mute, playable=1, has_lyrics=0)

        def put(who: str, total: float, **kw) -> int:
            return lib.save_performance(sid, who, {"total": total, "difficulty": "medio", "version": 2, **kw})
        put("Ana", 70.0, bleed=0.1, heard_speaker=False)
        put("Ana", 65.0, bleed=0.1, heard_speaker=True)       # marcada, mas nao e a melhor dela
        put("Bia", 87.0, bleed=0.3, heard_speaker=True)       # a caixa foi percebida pela nota, nao pelo volume
        put("Caio", 80.0, bleed=0.8)                          # sem a decisao de quem cantou: vale o volume
        put("Davi", 99.0, bleed=0.8, rejected=True)           # notebook antigo, que ja disse "nao entrou"
        rk = [(r["name"], r["best"], r["heard_speaker"]) for r in lib.ranking(session_only=True)]
        check("com caixa de som a nota entra no ranking, com a marca da melhor nota da pessoa",
              rk == [("Bia", 87.0, 1), ("Caio", 80.0, 1), ("Ana", 70.0, 0)] and lib.best_before(sid, "Bia", 0) == 87.0, str(rk))
        lib.db.conn.execute("ALTER TABLE performances DROP COLUMN heard_speaker")
        lib.db.conn.commit(); lib.db.conn.close()
        lib = Library(td / "k.db", roots=[])
        rk = [(r["name"], r["best"], r["heard_speaker"]) for r in lib.ranking()]
        check("banco de antes dos ajustes abre com todas as notas, sem marca",
              rk == [("Bia", 87.0, 0), ("Caio", 80.0, 0), ("Ana", 70.0, 0)], str(rk))
        for who, total in (("Bia", 91.0), ("Gil", 60.0), ("Hana", 50.0)):
            put(who, total, bleed=0.7, heard_speaker=True)
        for who, song in (("Eva", mute), ("Gil", sid), ("Hana", mute)):
            lib.enqueue(who, song)

        gs = GuestServer(lib, port=18787)
        gs.start()

        def get(path: str):
            url = f"http://127.0.0.1:18787{path}?s={lib.session['token']}"
            return json.loads(urllib.request.urlopen(url, timeout=5).read())
        marks = {r["name"]: r["speaker"] for r in get("/api/ranking")["rows"]}
        labels = {s["title"]: (s["label"], s["lyrics"]) for s in get("/api/songs")}
        gs.stop()
        check("o celular recebe a marca do ranking e o aviso de musica sem letra",
              marks == {"Bia": True, "Caio": False, "Ana": False, "Gil": True, "Hana": True}
              and labels == {"Com letra": ("pronta", True), "So instrumental": ("sem letra", False)}, f"{marks} {labels}")
        lib.db.conn.close()

        got = _open_app(td, """
from PySide6.QtCore import QMetaObject
import json
def items(it):
    return [it] + [x for k in it.childItems() for x in items(k)]
def texts(*only):
    # o que esta escrito na tela agora, com a cor
    seen = [t for t in items(win.contentItem()) if t.inherits("QQuickText") and t.isVisible() and t.property("text")]
    return [(t.property("text"), t.property("color").name()) for t in seen if not only or t.property("text") in only]
def inside(name, w, h):
    o = find(name)
    a, b = o.mapToScene(QPointF(0, 0)), o.mapToScene(QPointF(o.width(), o.height()))
    return o.isVisible() and a.x() >= 0 and a.y() >= 0 and b.x() <= w and b.y() <= h
print("MENU", json.dumps([d["label"] for d in val(win, "destinations")]))
care = ("Atualizar biblioteca", "Preparar todas as músicas", "Sílabas em todas")
screen("library"); before = len(texts(*care)); print("BIBLIOTECA", json.dumps(texts("sem letra", "pronta", "cantável")))
screen("settings"); find("settingsTabs").parentItem().parentItem().setProperty("tab", 2); spin(0.2)
after = len(texts(*care))
QMetaObject.invokeMethod(find("prepareAllButton"), "clicked"); spin(0.4)
print("CUIDAR", json.dumps([before, after, ab.warmStatus]))
screen("queue"); print("FILA", json.dumps(texts("sem letra", "pronta")))
perf._result = {"total": 84.2, "pitch": 83, "timing": 88, "stability": 79, "dynamics": 12, "coverage": 96, "difficulty": "medio",
                "best_combo": 41, "notes_hit": 212, "notes_total": 260, "heard_speaker": True, "worst": [{"start": 31.2, "midi": 62, "cents": 140}]}
perf.setSinger("Ana"); perf._set_state("finished"); spin(0.3)
print("FIM", json.dumps([t for t, _c in texts()]))
fit = []
for w, h in ((1100, 720), (1280, 720), (1440, 900), (1920, 1080)):
    win.setWidth(w); win.setHeight(h)
    screen("result"); fit.append((w, h, "fim", inside("resultColumn", w, h) and inside("speakerNote", w, h)))
    screen("ranking"); fit.append((w, h, "ranking", inside("podium", w, h) and inside("speakerLegend", w, h)))
print("CABE", json.dumps(fit))
""", db=td / "k.db", settings={"difficulty": "medio"})
    out = {ln.split(" ", 1)[0]: json.loads(ln.split(" ", 1)[1]) for ln in got if ln.startswith(("MENU ", "BIBLIOTECA ", "CUIDAR ", "FILA ", "FIM ", "CABE "))}
    check("menu com nomes de festa", out.get("MENU", [])[1:3] == ["Cantar", "Resultado"], str(out.get("MENU", got[-2:])))
    check("manutencao fora da biblioteca e funcionando em Configuracoes",
          out.get("CUIDAR", [])[:2] == [0, 3] and out["CUIDAR"][2] != "", str(out.get("CUIDAR")))
    ready, mute_, lists = ("pronta", "#00e5ff"), ("sem letra", "#ffb800"), [sorted(map(tuple, out.get(k, []))) for k in ("FILA", "BIBLIOTECA")]
    check("sem letra em cor de alerta na fila e na biblioteca", lists == [[ready, mute_, mute_], [ready, ready, mute_]], str(lists))   # na biblioteca ha tambem o pacote de _open_app
    end = out.get("FIM", [])
    check("fim de musica com caixa de som: vale, sem a barra Dinamica",
          any("a nota vale" in t for t in end) and not any("não entrou" in t for t in end)
          and "Dinâmica" not in end and {"Afinação", "Ritmo", "Estabilidade", "Cobertura"} <= set(end), str(end[-14:]))
    fit = out.get("CABE", [])
    check("sinal da caixa e legenda inteiros na janela, de 1100x720 a 1920x1080", len(fit) == 8 and all(f[3] for f in fit),
          str([f for f in fit if not f[3]]) if fit else str(got[-2:]))


def _open_app(td: Path, script: str, db: Path | None = None, settings: dict | None = None) -> list[str]:
    """Abre a interface inteira sem janela, num processo separado, roda o
    trecho e devolve o que ele imprimiu. Aviso de QML conta como falha."""
    import subprocess
    store = td / "settings.json"
    store.write_text(json.dumps({"last": settings or {}}), encoding="utf-8")
    code = f"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})
import main as M
from engine import library
from pathlib import Path
from PySide6.QtCore import QObject, QPointF, QCoreApplication
library.DEFAULT_ROOTS = library.DEFAULT_ROOTS[:1]      # so preparado/: com as musicas desta maquina as listas mudam
qt = M.QGuiApplication([])
store = M.SettingsStore(Path({str(store)!r}))
audio = M.AudioBridge(store, demo=True)
perf = M.PerformBridge(audio, None)
families = M.TypeFamilies()
ab = M.AppBridge(audio, perf, store, db_path=Path({str(db or td / "k.db")!r}), port=18785, offline=True, server="")
engine = M.QQmlApplicationEngine()
bad = []
engine.warnings.connect(lambda ws: bad.extend(w.toString() for w in ws))
for name, obj in (("audio", audio), ("perform", perf), ("typeFamilies", families), ("app", ab)):
    engine.rootContext().setContextProperty(name, obj)
engine.addImageProvider("qr", M.QrProvider())
engine.load(str(M.CLIENT_DIR / "qml" / "Main.qml"))
win = engine.rootObjects()[0]
def spin(s):
    t = time.time()
    while time.time() - t < s:
        QCoreApplication.processEvents(); time.sleep(0.005)
def screen(name):
    win.setProperty("current", M.SCREENS.index(name)); spin(0.3)
def find(name):
    return win.findChild(QObject, name)
def val(o, prop):
    v = o.property(prop)
    return v.toVariant() if hasattr(v, "toVariant") else v
spin(0.5)
{script}
for w in bad: print("AVISO", w)
sys.stdout.flush()
os._exit(0)
"""
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
    out = r.stdout.splitlines()
    if r.returncode or any(ln.startswith("AVISO") for ln in out):
        out.append("ERRO " + (r.stderr or "")[-600:])
        check("a interface abriu sem avisos", False, " | ".join(out)[-500:])
    return out


def call_checks() -> None:
    """Teste como participante (23/12/2026): quem e chamado ve o proprio nome e uma
    contagem, nada de quem cantou antes, e nenhum aviso tapa o que importa."""
    import tempfile
    from engine.library import Library
    print("\nchamada para cantar")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        for name, title in (("um", "Primeira"), ("dois", "Segunda")):
            _mini_package(td / "pacotes" / name, title, 8.0)
        lib = Library(td / "k.db", roots=[td / "pacotes"])
        lib.scan()
        ids = {s["title"]: s["id"] for s in lib.songs()}
        lib.enqueue("Ana", ids["Primeira"])
        lib.enqueue("Bia", ids["Segunda"], partner="Caio")
        for i in range(12):
            lib.enqueue(f"Pessoa {i}", ids["Primeira"])
        lib.db.conn.close()
        got = _open_app(td, """
from PySide6.QtCore import QBuffer, QMetaObject, QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
import json
photo = QImage(64, 64, QImage.Format.Format_RGB32); photo.fill(Qt.GlobalColor.green)
buf = QBuffer(); buf.open(QBuffer.OpenModeFlag.WriteOnly); photo.save(buf, "JPG")
ab.photos.save("Ana", bytes(buf.data()))
def items(it):
    return [it] + [x for k in it.childItems() for x in items(k)]
def shown(text):
    return [t for t in items(win.contentItem()) if t.inherits("QQuickText") and t.isVisible() and text in t.property("text")]
def until(f, s=10.0):
    t = time.time()
    while time.time() - t < s and not f():
        QCoreApplication.processEvents(); time.sleep(0.003)
    return round(time.time() - t, 1)
def key(k):
    QTest.keyClick(win, k); spin(0.1)
def box(o):
    a, b = o.mapToScene(QPointF(0, 0)), o.mapToScene(QPointF(o.width(), o.height()))
    return [round(v) for v in (a.x(), a.y(), b.x(), b.y())]
def apart(a, b):
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]
out = {"nivel": perf.difficulty}
called, score, warn = find("calledName"), find("scoreBar"), find("speakerWarning")

ab.startNext(); until(lambda: perf.state == "ready"); spin(0.1)
out["chamada"] = [called.isVisible() and called.property("text"), called.property("font").pixelSize(), score.isVisible(), len(shown("Fone no ouvido"))]
faces = [i for i in items(called.parentItem().parentItem()) if i.inherits("QQuickImage")]
until(lambda: any(i.implicitWidth() > 0 for i in faces), 3)          # so tem tamanho a imagem que carregou
out["foto"] = [ab.photos.path("Ana").name in i.property("source").toString() for i in faces if i.implicitWidth() > 0]
key(Qt.Key.Key_Space); counting = [perf.state, len(shown("prepare-se")), called.isVisible()]
key(Qt.Key.Key_Space); cancelled = [perf.state, len(shown("prepare-se")), called.isVisible()]
key(Qt.Key.Key_Space); wait = until(lambda: perf.state == "playing") + 0.1
out["contagem"] = [counting, cancelled, wait, score.isVisible()]

perf.togglePause(); find("speakerTimer").setProperty("interval", 300)
usual = warn.isVisible()
perf._snap = {"bleedWarn": True, "live": 42.0, "trail": [(0.1, 57.0)]}; perf.frameChanged.emit()
first = [warn.isVisible(), len(shown("A nota vale"))]
spin(0.5); gone = warn.isVisible()
perf._snap = {}; perf.frameChanged.emit(); perf._snap = {"bleedWarn": True, "live": 42.0}; perf.frameChanged.emit()
out["caixa"] = [usual, first, gone, warn.isVisible()]
perf.finishNow(); until(lambda: perf.state in ("finished", "error"))

perf._snap = {"live": 42.0, "trail": [(0.1, 57.0)]}; perf.frameChanged.emit()
ab.startNext()          # ainda sem processar nada: e a primeira coisa que a tela mostra
out["limpa"] = [perf.state, called.property("text"), len(shown("Primeira")), score.isVisible(), perf.liveScore, len(perf.notes)]
until(lambda: perf.state == "ready"); spin(0.1)
out["dupla"] = [called.property("text"), len(shown("Segunda"))]
perf._snap = {"bleedWarn": True}; perf.frameChanged.emit()
out["outra"] = find("speakerTimer").property("running")

fit = []
card, qr = find("joinCard"), find("queueQr")
info = {"singer": "Convidada com nome comprido", "partner": "Bia", "title": "Uma musica de nome bem comprido para o cartao", "artist": "Artista",
        "photo": "", "partnerPhoto": "", "color": "#FF2D92", "partnerColor": "#00E5FF", "place": 3}
for w, h in ((1100, 720), (1280, 720), (1440, 900), (1920, 1080)):
    win.setWidth(w); win.setHeight(h); screen("queue")
    ab.guestQueued.emit(info); spin(0.5)
    c, call = box(card), box(shown("Chamar para cantar")[0].parentItem())
    fit.append([w, h, card.isVisible(), c[0] >= 0 and c[1] >= 0 and c[2] <= w and c[3] <= h, apart(c, box(qr)), apart(c, call), c])
out["cartao"] = fit
out["texto"] = [t.property("text") for t in shown("na fila") if "Convidada" in t.property("text")]
waiting = len(ab.queue)
QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint((c[0] + c[2]) // 2, (c[1] + c[3]) // 2)); spin(0.1)
out["fecha"] = [card.isVisible(), len(ab.queue) == waiting]
screen("library"); ab.guestQueued.emit(info); spin(0.5)
out["fora"] = box(card)
print("CHAMADA", json.dumps(out))
""", db=td / "k.db")
    r = next((json.loads(ln.split(" ", 1)[1]) for ln in got if ln.startswith("CHAMADA ")), {})
    check("quem nunca escolheu o nivel comeca no Muito facil", r.get("nivel") == "muito_facil", str(r.get("nivel", got[-3:])))
    check("tela de chamada com o nome grande, sem pontuacao antes da musica", r.get("chamada") == ["Ana", 72, False, 0], str(r.get("chamada")))
    check("foto da pessoa na tela de chamada", r.get("foto") == [True], str(r.get("foto")))
    n = r.get("contagem", [None, None, 0, None])
    check("contagem de 3 s antes da musica, e espaco cancela",
          n[0] == ["ready", 1, False] and n[1] == ["ready", 0, True] and 2.7 <= n[2] <= 3.6 and n[3] is True, str(n))
    check("aviso da caixa de som aparece uma vez por musica e sai sozinho",
          r.get("caixa") == [False, [True, 1], False, False] and r.get("outra") is True, f"{r.get('caixa')} {r.get('outra')}")
    check("quem e chamado nao ve nada da musica anterior", r.get("limpa") == ["loading", "Bia & Caio", 0, False, 0.0, 0], str(r.get("limpa")))
    check("dupla chamada pelos dois nomes", r.get("dupla", [""])[0] == "Bia & Caio" and r["dupla"][1] > 0, str(r.get("dupla")))
    fit = r.get("cartao", [])
    check("aviso de quem entrou na fila fora do QR e do botao de chamar, de 1100x720 a 1920x1080",
          len(fit) == 4 and all(all(f[2:6]) for f in fit), str([f for f in fit if not all(f[2:6])] or fit))
    check("aviso de dupla no plural, no canto de cima nas outras telas, e o clique so fecha",
          r.get("texto") == ["Convidada com nome comprido & Bia entraram na fila"] and r.get("fecha") == [False, True]
          and r.get("fora", [0, 0, 0])[1:3] == [32, 1888], f"{r.get('texto')} {r.get('fecha')} {r.get('fora')}")


def window_checks() -> None:
    """Telas em janela pequena, festa nova e aparelho plugado com o app aberto."""
    import tempfile
    from bridges.audio_bridge import AudioBridge
    from engine import devices
    from engine.library import Library
    from engine.settings_store import SettingsStore
    print("\njanelas, festa nova e aparelhos")
    from main import keep_screen_on
    check("a tela nao apaga com o app aberto (o Windows aceitou o pedido)", keep_screen_on())
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        lib = Library(td / "k.db", roots=[])
        sid = lib.db.upsert_song(title="Musica", artist="A", content_hash="h", playable=1)[0]
        for i in range(15):
            lib.enqueue(f"Pessoa {i}", sid)
        for i in range(6):
            lib.save_performance(sid, f"Pessoa {i}", {"total": 90 - i, "difficulty": "medio", "version": 2})
        lib.db.run("UPDATE sessions SET created_at=created_at-11*86400")
        old_code = lib.session["token"]
        lib.db.conn.close()
        got = _open_app(td, """
from PySide6.QtCore import QMetaObject
import json
tv = []
def named(it, name):
    # linha de lista nao e filha para o findChildren: procura pelo que aparece
    return ([it] if it.objectName() == name else []) + [x for k in it.childItems() for x in named(k, name)]
def titled(it):
    # os cartoes (Panel) de uma aba, soltos ou dentro de uma coluna
    own = [it] if it.metaObject().indexOfProperty("subtitle") >= 0 else []
    return own + [x for k in it.childItems() for x in titled(k)]
cards = []
def edges(name, w, h):
    # o que nao pode sair da janela: cantos do item, ja com a escala da tela
    o = find(name)
    a, b = o.mapToScene(QPointF(0, 0)), o.mapToScene(QPointF(o.width(), o.height()))
    tv.append((w, h, name, a.x() >= 0 and a.y() >= 0 and b.x() <= w and b.y() <= h, [round(v) for v in (a.x(), a.y(), b.x(), b.y())]))
old, new = find("oldPartyDialog"), find("newPartyDialog")
print("FESTA", old.property("opened"), ab.party["since"], ab.sessionCode)
QMetaObject.invokeMethod(old, "close"); spin(0.3)
perf._result = {"total": 84.2, "pitch": 83, "timing": 88, "stability": 79, "dynamics": 55, "coverage": 96, "difficulty": "medio",
                "best_combo": 41, "notes_hit": 212, "notes_total": 260, "worst": [{"start": 31.2, "midi": 62, "cents": 140}]}
perf.setSinger("Ana"); perf._set_state("finished"); spin(0.3)
out = []
for w, h in ((1100, 720), (1280, 720), (1440, 900), (1920, 1080)):
    win.setWidth(w); win.setHeight(h)
    screen("settings")
    tabs = find("settingsTabs")
    settings = tabs.parentItem().parentItem()
    for t in range(5):
        settings.setProperty("tab", t); spin(0.12)
        page = tabs.childItems()[t]
        top = max(0, page.property("contentHeight") - page.height())
        page.setProperty("contentY", top); spin(0.03)
        cols = page.property("contentItem").childItems()[0]
        panels = [p for p in cols.childItems() if p.height() > 1]
        low = max(p.mapToScene(QPointF(0, p.height())).y() for p in panels)
        side = max(p.mapToScene(QPointF(p.width(), 0)).x() for p in panels)
        out.append((w, h, t, round(low), round(side), top > 0))
        cards += [(w, t, c.property("title"), round(c.width())) for c in titled(cols)]
    screen("queue")
    lst = find("queueList")
    lst.setProperty("contentY", lst.property("contentHeight") - lst.height())
    out.append((w, h, "fila", round(lst.mapToScene(QPointF(0, lst.height())).y()), 0, lst.property("contentHeight") > lst.height()))
    edges("queueQr", w, h)
    screen("result"); edges("resultColumn", w, h); edges("resultQr", w, h)
    screen("mic"); edges("micLane", w - 32, h)
    screen("ranking"); edges("podium", w, h)
    names = named(find("rankingScreen"), "rankName")
    tv.append((w, h, "nomes", len(names) >= 3 and not any(n.property("truncated") for n in names),
               [(n.property("text"), n.property("truncated")) for n in names]))
print("TELAS", json.dumps(out)); print("CARTOES", json.dumps(cards))
print("TV", json.dumps(tv))
QMetaObject.invokeMethod(new, "open"); spin(0.3)
print("NOVA", ab.sessionCode, len(ab.queue))
QMetaObject.invokeMethod(new, "accepted"); spin(0.3)
print("NOVA", ab.sessionCode, len(ab.queue), ab.party["old"])
""", db=td / "k.db")
        line = {ln.split()[0]: ln for ln in got if ln.startswith(("FESTA", "TELAS", "CARTOES", "TV"))}
        since = time.strftime("%d/%m/%Y", time.localtime(time.time() - 11 * 86400))
        check("abrir o app com a festa de outro dia pergunta se e uma nova",
              line.get("FESTA") == f"FESTA True {since} {old_code}", line.get("FESTA", str(got[-3:])))
        rows = json.loads(line.get("TELAS", "TELAS []")[6:])
        cut = [r for r in rows if r[3] > r[1] or r[4] > r[0]]
        check("todo ajuste e toda a fila podem ser alcancados, de 1100x720 a 1920x1080", len(rows) == 24 and not cut,
              str(cut) if cut else f"{sum(r[5] for r in rows)} de {len(rows)} telas usam rolagem")
        cards = json.loads(line.get("CARTOES", "CARTOES []")[8:])
        thin = [c for c in cards if c[3] < 500]              # sem largura, os textos ficam um por cima do outro
        check("cartoes das configuracoes com largura de leitura, nas cinco abas", {c[1] for c in cards} == set(range(5)) and not thin,
              str(thin) if thin else f"{len(cards)} medidas, o menor com {min(c[3] for c in cards)}" if cards else str(got[-2:]))
        tv = json.loads(line.get("TV", "TV []")[3:])
        out = [r[:3] + r[4:] for r in tv if not r[3]]
        check("nota, botoes, QR e nomes inteiros na janela, de 1100x720 a 1920x1080", len(tv) == 24 and not out,
              str(out) if out else f"{len(tv)} medidas")
        steps = [ln.split()[1:] for ln in got if ln.startswith("NOVA")]
        check("festa nova so depois de confirmar", len(steps) == 2 and steps[0] == [old_code, "15"]
              and steps[1][0] != old_code and steps[1][1:] == ["0", "False"], str(steps))

        # microfone plugado depois de abrir o app
        mics = [devices.Device(0, "Microfone do notebook", "MME", 1, 44100.0, 90.0)]
        real = devices.host_apis, devices.list_devices, devices.default_index, devices.rescan
        devices.host_apis = lambda: ["MME"]
        devices.list_devices = lambda api, kind: list(mics) if kind == "input" else [devices.Device(9, "Caixa", "MME", 2, 44100.0, 90.0)]
        devices.default_index = lambda api, kind: None
        devices.rescan = lambda: None
        try:
            store = SettingsStore(td / "s.json")
            store.set_last(input_key="MME|Microfone USB")        # o preferido, usado na festa passada
            a = AudioBridge(store)
            before = a._in_dev().name
            mics.append(devices.Device(1, "Microfone USB", "MME", 1, 48000.0, 90.0))
            msg = a.rescan()
            check("microfone plugado com o app aberto aparece, e volta a ser o escolhido",
                  before == "Microfone do notebook" and a._in_dev().name == "Microfone USB" and msg == "Encontrado: Microfone USB", msg)
            del mics[1]
            check("microfone tirado e avisado", a.rescan() == "Saiu: Microfone USB" and a._in_dev().name == "Microfone do notebook")
        finally:
            devices.host_apis, devices.list_devices, devices.default_index, devices.rescan = real


def server_checks() -> None:
    """Modo servidor com queda de internet: nada se perde e a festa continua."""
    import http.server
    import tempfile
    import threading
    import urllib.error
    import urllib.request
    import soundfile as sf
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "karaoke-server"))
    import api
    from engine import server_client as sc
    from engine.guest_server import GuestServer
    from engine.photos import PhotoStore
    print("\nmodo servidor e queda de internet")
    old_cache, old_transfer = sc.CACHE, api.TRANSFER
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        sc.CACHE, api.TRANSFER = td / "notebook" / "cache", td / "transfer"
        srv = api.Server(db=td / "casa.db")
        srv.lib.roots = [td / "pacotes"]
        for name, title in (("um", "Primeira"), ("dois", "Segunda")):
            _mini_package(td / "pacotes" / name, title)
        srv.lib.scan()
        web_api = _Api(lambda: api.build_app(srv), 18776)
        web_api.up()
        try:
            base = "http://127.0.0.1:18776"
            ids = {s["title"]: s["id"] for s in srv.lib.songs()}
            one, two = ids["Primeira"], ids["Segunda"]

            def raw(path: str, body: dict, headers: dict) -> int:
                req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json", **headers})
                try:
                    return urllib.request.urlopen(req, timeout=5).status
                except urllib.error.HTTPError as e:
                    return e.code
            codes = [raw("/api/trash", {"song_id": one}, {"Origin": "http://site-qualquer.example"}),
                     raw("/api/rpc", {"method": "songs"}, {"Sec-Fetch-Site": "cross-site"}),
                     raw("/api/rpc", {"method": "songs"}, {})]
            check("servidor recusa alteracao pedida por um site aberto no navegador",
                  codes == [403, 403, 200] and len(srv.lib.songs()) == 2, str(codes))

            notes: list[str] = []
            c = sc.ServerClient(base, on_note=notes.append)
            check("sem falar com o servidor ainda, a lista vem vazia na hora e nao trava", c.lib.songs() == [])
            check("primeira consulta conecta e traz a biblioteca", c.poll() and c.online and len(c.lib.songs()) == 2)

            # audio leve na rede, 16 bits no cache, mesmo tamanho
            d = sc.CACHE / str(one)
            c.ensure_local(d)
            src, got = sf.info(str(td / "pacotes/um/instrumental.wav")), sf.info(str(d / "instrumental.wav"))
            sent = sorted(p.suffix for p in (api.TRANSFER / str(one)).iterdir())
            a, _ = sf.read(str(td / "pacotes/um/instrumental.wav")); b, _ = sf.read(str(d / "instrumental.wav"))
            lag = int(np.argmax(np.correlate(b[4000:12000, 0], a[4200:11800, 0], "valid"))) - 200
            check("musica chega leve, inteira e sem deslocar",
                  sent == [".ogg", ".ogg"] and got.frames == src.frames and got.subtype == "PCM_16" and lag == 0,
                  f"{got.frames} amostras, deslocamento {lag}")
            t = (d / "lyrics.json").stat().st_mtime_ns
            c.ensure_local(d)
            check("musica ja baixada nao baixa de novo", (d / "lyrics.json").stat().st_mtime_ns == t)
            whole = (d / "reference.npz").read_bytes()
            (d / "reference.npz").write_bytes(whole[:len(whole) // 2])
            hurt = sc.ready_offline(one)
            c.ensure_local(d)
            check("arquivo cortado no cache e percebido e baixado de novo",
                  not hurt and (d / "reference.npz").read_bytes() == whole and sc.ready_offline(one))
            c.can_ogg = False
            c.ensure_local(sc.CACHE / str(two))
            check("servidor antigo continua servindo em FLAC", [p.suffix for p in (api.TRANSFER / str(two)).iterdir()] == [".flac"] * 2)
            import shutil
            shutil.rmtree(sc.CACHE / str(two))

            q = c.lib.enqueue("Ana", one)
            c.poll()
            check("fila da TV e do celular saem da mesma lista", c.lib.next_item()["id"] == q["id"]
                  and c.lib.my_queue("ana")[0]["ahead"] == 0 and c.lib.party_queue()["next"][0]["singer"] == "Ana")

            # ---- cai a internet
            web_api.down()
            c.poll(); c.poll()
            check("queda avisada uma vez, depois de duas consultas sem resposta",
                  not c.online and len(notes) == 1 and "já baixadas" in notes[0], str(notes)[:90])
            t0 = time.time()
            ok_cached = c.ensure_local(d) == d
            try:
                c.ensure_local(sc.CACHE / str(two)); msg = ""
            except sc.ServerError as e:
                msg = str(e)
            check("sem internet, musica ja baixada toca e a outra explica o motivo",
                  ok_cached and "ainda não foi baixada" in msg and time.time() - t0 < 0.5, f"{time.time() - t0:.2f} s, {msg[:60]}")
            c.lib.start_singing(item_id=q["id"])
            pid = c.lib.save_performance(one, "Ana", {"total": 71.0, "version": 1, "saved_to": "x/performance_1.json"})
            c.lib.set_queue_state(q["id"], "done")
            new = c.lib.enqueue("Bia", one, requested_by="convidado", partner="Caio")
            c.lib.start_singing(item_id=new["id"])
            pq = c.lib.party_queue()
            check("sem internet a fila anda e aceita pedido", pid == 0 and pq["now"]["singer"] == "Bia"
                  and pq["now"]["partner"] == "Caio" and [x["singer"] for x in pq["done"]] == ["Ana"], str(new))
            try:
                for _ in range(4):
                    c.lib.enqueue("Edu", one, requested_by="convidado")
                over = False
            except ValueError:
                over = True
            check("limite por convidado vale tambem sem internet", over)

            # o convidado, no celular, recebe resposta normal (nao erro 500)
            gs = GuestServer(c.lib, port=18777, photos=PhotoStore(td / "fotos"))
            gs.start()
            tok = c.lib.session["token"]
            def page(path: str) -> tuple[int, str]:
                try:
                    r = urllib.request.urlopen(f"http://127.0.0.1:18777{path}s={tok}", timeout=5)
                    return r.status, r.read().decode()
                except urllib.error.HTTPError as e:
                    return e.code, e.read().decode()
            c1, c2 = page("/api/party?"), page("/api/ranking?")
            check("celular ve a fila sem internet, e o ranking explica em vez de dar erro",
                  c1[0] == 200 and "Bia" in c1[1] and c2[0] == 503 and "sem internet" in c2[1], f"{c1[0]} {c2}")
            gs.stop()

            # ---- fecha e abre o app ainda sem internet
            c2 = sc.ServerClient(base)
            check("abrir o app sem internet mostra a biblioteca, a fila e o codigo da festa",
                  len(c2.lib.songs()) == 2 and c2.lib.party_queue()["now"]["singer"] == "Bia"
                  and c2.lib.session["token"] == srv.lib.session["token"] and c2.pending_notes() == 1)
            c2.lib.save_performance(one, "Bia", {"total": 64.0, "version": 1, "saved_to": "x/performance_2.json"})
            c2.lib.outbox.add("metodo_que_nao_existe", 1)
            c2.lib.set_queue_state(new["id"], "done")

            # ---- volta a internet
            time.sleep(1.1)
            web_api.up()
            told: list[str] = []
            c2.on_note = told.append
            c2.poll()
            rows = srv.lib.db.q("SELECT s.name, p.total, p.started_at FROM performances p JOIN singers s ON s.id=p.singer_id ORDER BY p.id")
            fila = {x["singer"]: x["state"] for x in srv.lib.queue(include_done=True)}
            check("notas guardadas sobem sozinhas quando a internet volta",
                  [(r["name"], r["total"]) for r in rows] == [("Ana", 71.0), ("Bia", 64.0)] and "2 nota(s)" in " ".join(told), str(told))
            check("nota atrasada entra com a hora em que foi cantada", time.time() - rows[0]["started_at"] > 1.0,
                  f"{time.time() - rows[0]['started_at']:.1f} s atras")
            check("fila do servidor fica igual a da sala", fila.get("Ana") == "done" and fila.get("Bia") == "done", str(fila))
            check("pedido que o servidor nao aceita fica separado e nao trava o resto",
                  len(c2.lib.outbox) == 0 and [x["method"] for x in c2.lib.outbox.refused] == ["metodo_que_nao_existe"])
            srv.lib.save_performance(one, "Ana", {"total": 71.0, "version": 1, "saved_to": "x/performance_1.json"})
            check("nota reenviada nao conta duas vezes", srv.lib.db.one("SELECT COUNT(*) c FROM performances")["c"] == 2)
        finally:
            web_api.down()
            sc.CACHE, api.TRANSFER = old_cache, old_transfer

        # download que cai no meio: continua de onde parou, e so entrega inteiro
        blob = os.urandom(200_000)
        hits: list[str] = []

        class Cut(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): ...
            def do_GET(self):
                rng = self.headers.get("Range")
                hits.append(rng or "tudo")
                start = int(rng[6:-1]) if rng else 0
                body = blob[start:]
                self.send_response(206 if rng else 200)
                self.send_header("Content-Length", str(len(body)))
                if rng:
                    self.send_header("Content-Range", f"bytes {start}-{len(blob) - 1}/{len(blob)}")
                self.end_headers()
                always = "sempre" in self.path
                self.wfile.write(body[:60_000] if always or not rng else body)
                self.close_connection = True
                if always:                      # nunca passa dos primeiros bytes
                    blob_stuck.append(1)
        blob_stuck: list[int] = []
        h = http.server.ThreadingHTTPServer(("127.0.0.1", 18778), Cut)
        threading.Thread(target=h.serve_forever, daemon=True).start()
        http_ = sc.Http("http://127.0.0.1:18778")
        http_.download("/arquivo", td / "a.bin")
        check("download que cai no meio continua de onde parou e chega inteiro",
              (td / "a.bin").read_bytes() == blob and hits == ["tudo", "bytes=60000-"], str(hits))
        tries, sc.DOWNLOAD_TRIES = sc.DOWNLOAD_TRIES, 2
        try:
            http_.download("/sempre", td / "b.bin"); err = ""
        except sc.OfflineError as e:
            err = str(e)
        finally:
            sc.DOWNLOAD_TRIES = tries
        check("arquivo pela metade nunca e entregue como bom", "interrompido" in err and not (td / "b.bin").exists()
              and not (td / "b.bin.part").exists(), err)
        from providers import net
        try:
            net.download("http://127.0.0.1:18778/sempre", td / "c.mp3"); err = ""
        except net.NetError as e:
            err = str(e)
        check("musica baixada pela metade nao segue para o preparo", "incompleto" in err and not (td / "c.mp3").exists(), err)
        h.shutdown()


def load_checks() -> None:
    """Volume ao vivo, uma musica aberta por vez e o nome da biblioteca na TV."""
    import tempfile
    qt_app()
    from PySide6.QtCore import QCoreApplication
    from bridges import perform_bridge as pb
    from bridges.audio_bridge import AudioBridge
    from engine.library import Library
    from engine.player import Mix
    from engine.settings_store import SettingsStore
    print("\nvolume ao vivo e carga da musica")
    sr, hop = 48000, 480
    t = np.arange(sr) / sr
    inst = np.column_stack([0.9 * np.sin(2 * np.pi * 200 * t)] * 2).astype(np.float32)
    guide = np.column_stack([0.5 * np.sin(2 * np.pi * 300 * t)] * 2).astype(np.float32)
    m = Mix(inst, guide, (0.8, 0.0))
    out = np.full((hop, 2), 9.0, np.float32)
    a = m.read(0, out) == hop and np.allclose(out, inst[:hop] * 0.8, atol=1e-6)
    m.set_gains(0.2, 0.3)
    m.read(hop, out)
    jump = float(np.abs(np.diff(out[:, 0])).max())       # degrau entre amostras vizinhas: estalo
    m.read(2 * hop, out)
    b = np.allclose(out, inst[2 * hop:3 * hop] * 0.2 + guide[2 * hop:3 * hop] * 0.3, atol=1e-5)
    check("volume muda no meio da musica, em rampa, sem estalo", a and b and jump < 0.05, f"maior degrau {jump:.3f}")
    m.set_gains(1.0, 1.0, ramp=False)
    top = 0.0
    for k in range(0, sr, hop):
        m.read(k, out)
        top = max(top, float(np.abs(out).max()))
    check("musica e voz no maximo nao estouram", 0.85 < top <= 1.0001, f"pico {top:.2f}")
    n = m.read(sr - 100, out)
    check("depois do fim da musica vem silencio", n == 100 and not out[100:].any())
    t0 = time.perf_counter()
    for k in range(2000):
        m.set_gains(0.5, 0.5) if k % 2 else None
        m.read(k % 90 * hop, out)
    us = (time.perf_counter() - t0) / 2000 * 1e6
    m.set_gains(0.5, 0.0, ramp=False)
    t0 = time.perf_counter()
    for k in range(2000):
        m.read(k % 90 * hop, out)
    check("o volume ao vivo cabe com folga no bloco de 10 ms", (time.perf_counter() - t0) / 2000 < 0.001,
          f"{(time.perf_counter() - t0) / 2000 * 1e6:.0f} us por bloco ({us:.0f} us mexendo no volume)")

    opened: list = []

    class Spy(pb.DemoPlayer):
        fail = False

        def __init__(self, *a, **k) -> None:
            super().__init__(*a, **k)
            self.closed = False
            opened.append(self)

        def start(self) -> None:
            if Spy.fail:
                raise RuntimeError("dispositivo ocupado")
            super().start()

        def close(self) -> None:
            self.closed = True
            super().close()

    def pump(s: float, until=None) -> None:
        t = time.time()
        while time.time() - t < s and not (until and until()):
            QCoreApplication.processEvents()
            time.sleep(0.005)
    real, pb.DemoPlayer = pb.DemoPlayer, Spy
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        try:
            one, two = _mini_package(td / "p" / "um", "Primeira"), _mini_package(td / "p" / "dois", "Segunda")
            store = SettingsStore(td / "s.json")
            perf = pb.PerformBridge(AudioBridge(store, demo=True), one)
            perf.loadFrom(str(one))
            perf.loadFrom(str(two))
            pump(5, lambda: perf.state == "ready")
            pump(0.5)
            alive = [p for p in opened if not p.closed]
            check("escolher duas musicas seguidas abre uma so, a ultima", perf.title == "Segunda" and len(alive) == 1, f"{len(alive)} aberta(s)")
            perf.setMix(0.5, 0.2)
            check("barra de volume chega na musica que esta tocando", alive[0].mix._target == (0.5, 0.2))
            perf.play()
            perf._finish()                      # calculando a nota quando a pessoa recomeca
            perf.restart()
            pump(5, lambda: perf.state == "ready")
            pump(0.5)
            check("nota de uma musica abandonada nao aparece na seguinte", perf.state == "ready" and not perf.result, perf.state)
            before = len(opened)
            perf.loadFrom(str(one))
            perf.shutdown()
            pump(1.0)
            check("fechar durante a carga nao deixa audio aberto", all(p.closed for p in opened) and len(opened) == before)
            Spy.fail = True
            perf.loadFrom(str(one))
            pump(5, lambda: perf.state == "error")
            Spy.fail = False
            check("placa de som que falha nao fica presa aberta", perf.state == "error" and opened[-1].closed, perf.error[:60])

            # nome trocado na biblioteca x nome que veio da letra
            (one / "lyrics.json").write_text(json.dumps({"lines": [], "source": {"title": "Nome da letra", "artist": "Artista da letra"}}), encoding="utf-8")
            lib = Library(td / "k.db", roots=[td / "p"])
            lib.scan()
            sid = lib.song_by_dir(one)["id"]
            lib.rename_song(sid, "Nome Que Eu Dei", "Banda Que Eu Dei")
            perf.loadFrom(str(one))
            pump(5, lambda: perf.state == "ready")
            check("musica renomeada aparece com o nome novo na TV", (perf.title, perf.artist) == ("Nome Que Eu Dei", "Banda Que Eu Dei"),
                  f"{perf.title}, {perf.artist}")
            perf.shutdown()
        finally:
            pb.DemoPlayer = real


def turn_checks() -> None:
    """De quem e a vez (festa de teste, 23/12/2026): quem nao abre nao trava a fila,
    ninguem e cortado sem pergunta e quem estava na vez nao some com o app."""
    import tempfile
    qt_app()
    from PySide6.QtCore import QCoreApplication
    from bridges.app_bridge import AppBridge, _Remote
    from bridges.audio_bridge import AudioBridge
    from bridges.perform_bridge import PerformBridge
    from engine import server_client as sc
    from engine.settings_store import SettingsStore
    print("\na vez de cada pessoa")

    def pump(s: float, until=None) -> bool:
        t = time.time()
        while time.time() - t < s:
            QCoreApplication.processEvents()
            time.sleep(0.005)
            if until and until():
                return True
        return False
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        good, bad = _mini_package(td / "pacotes" / "boa", "Boa", 30.0), _mini_package(td / "pacotes" / "ruim", "Ruim")
        store = SettingsStore(td / "s.json")
        audio = AudioBridge(store, demo=True)
        perf = PerformBridge(audio, good)
        toasts: list[str] = []
        asks: list[dict] = []

        def new_app() -> AppBridge:
            ab = AppBridge(audio, perf, store, db_path=td / "k.db", port=18787, offline=True)
            ab.lib.roots = [td / "pacotes"]
            ab.toast.connect(toasts.append)
            ab.askCut.connect(asks.append)
            return ab
        ab = new_app()
        ab.lib.scan()
        ids = {s["title"]: s["id"] for s in ab.lib.songs()}

        def up() -> list[str]:
            return [q["singer"] for q in ab.lib.party_queue()["next"]]

        def on() -> str:
            return (ab.lib.party_queue()["now"] or {}).get("singer", "")

        def call(want=("ready", "error")) -> str:
            ab._state_at = 0.0                      # ja passou o tempo do toque duplo
            ab.startNext()
            pump(5, lambda: perf.state in want)
            return f"{perf.singer} {perf.state}"
        try:
            # 1. dois pedidos que nao abrem na frente: antes se revezavam para sempre
            for who, title in (("Ana", "Ruim"), ("Bia", "Ruim"), ("Caio", "Boa"), ("Duda", "Boa")):
                ab.lib.enqueue(who, ids[title])
            (bad / "notes.json").rename(bad / "sumiu.json")
            got = [call(), up(), call(), up(), ab.otherNext, call(), up()]
            check("dois pedidos que nao abrem nao travam a fila: a terceira pessoa e chamada",
                  got == ["Ana error", ["Bia", "Ana", "Caio", "Duda"], "Bia error", ["Caio", "Ana", "Bia", "Duda"], True,
                          "Caio ready", ["Ana", "Bia", "Duda"]], str(got))
            perf.play()
            perf.finishNow()
            pump(8, lambda: perf.state == "finished")
            got = [call(), up(), "de novo" in toasts[-1], call(), up()]
            check("quem falha outra vez vai para o fim, e a festa anda uma chamada depois",
                  got == ["Ana error", ["Duda", "Bia", "Ana"], True, "Duda ready", ["Bia", "Ana"]], str(got))
            (bad / "sumiu.json").rename(bad / "notes.json")

            # 2. toque duplo e quem foi chamado e nao comecou
            ab._state_at = time.monotonic()
            ab.startNext()
            got = [on(), up(), "Duda" in toasts[-1]]
            check("segundo toque em chamar nao pula ninguem", got == ["Duda", ["Bia", "Ana"], True], str(got))
            got = [call(), on(), up()]
            check("quem foi chamado e nao cantou volta para logo depois de quem entrou",
                  got == ["Bia ready", "Bia", ["Duda", "Ana"]] and not ab.lib.party_queue()["done"][0]["singer"] == "Duda", str(got))
            ab.sing(ids["Boa"], "Eva", "")
            pump(5, lambda: perf.state == "ready")
            got = [perf.singer, on(), up()]
            check("cantar agora tambem devolve quem estava na vez, para o primeiro lugar", got == ["Eva", "", ["Bia", "Duda", "Ana"]], str(got))

            # 3. pergunta antes de cortar, na TV
            perf.play()
            pump(0.3)
            asks.clear()
            ab.startNext()
            got = [len(asks), asks and "Eva" in asks[0]["title"] and "Boa" in asks[0]["text"], perf.state, on(), up()]
            check("com musica tocando, chamar pergunta antes e nada muda",
                  got == [1, True, "playing", "Eva", ["Bia", "Duda", "Ana"]], str(got))
            perf.togglePause()
            ab.sing(ids["Boa"], "Gil", "")
            check("em pausa tambem, e o nome novo nao entra antes da resposta", len(asks) == 2 and ab.singer == "Eva" and perf.state == "paused")
            ab.startNext()
            ab.cutNow()
            pump(5, lambda: perf.state == "ready")
            got = [perf.singer, on(), up(), ab.lib.party_queue()["done"][0]["singer"]]
            check("com a resposta sim, a pessoa seguinte entra", got == ["Bia", "Bia", ["Duda", "Ana"], "Eva"], str(got))

            # 4. a mesma pergunta pelo celular
            rem = _Remote(ab)
            perf.play()
            pump(0.2)
            asks.clear()
            q = rem.command("next", {"asks": 1}).get("ask") or {}
            again = rem.command("next", {"asks": 1, "force": (q.get("id") or 0) - 1})
            pump(0.2)
            got = ["Bia" in q.get("title", ""), "ask" in again, perf.singer, asks]
            check("pelo celular a pergunta volta para quem pediu, e nao aparece na TV", got == [True, True, "Bia", []], str(got))
            rem.command("next", {})
            pump(0.2)
            check("pagina antiga, que nao sabe perguntar: a TV pergunta", len(asks) == 1 and perf.singer == "Bia")
            got = rem.command("next", {"asks": 1, "force": q.get("id")})
            pump(5, lambda: perf.state == "ready")
            check("com o sim do celular, chama", got == {} and perf.singer == "Duda" and up() == ["Ana"], f"{got} {perf.singer} {up()}")
            for _ in range(2):
                rem.command("queue", {"song_id": ids["Boa"], "name": "Hugo"})
            pump(0.3)
            check("dois toques em por na fila, no controle, criam um pedido so", up() == ["Ana", "Hugo"], str(up()))

            # 5. passar a vez
            ab.passTurn(ab.queue[0]["id"])
            check("passar a vez troca com quem vem depois", up() == ["Hugo", "Ana"] and "Ana" in toasts[-1] and "Hugo" in toasts[-1], str(up()))

            # 6. o app fecha com alguem na vez
            ab.shutdown()
            perf.release()
            ab = new_app()
            got = [on(), up()]
            check("app que fechou na vez de alguem devolve a pessoa para a frente da fila", got == ["", ["Duda", "Hugo", "Ana"]], str(got))
            pump(1.8)
            check("e a tela diz por que", "Duda" in toasts[-1] and "fechou" in toasts[-1], toasts[-1])
            ab.lib.start_singing(item_id=ab.queue[0]["id"])         # outra TV da mesma festa chamou
            ab.shutdown()
            ab = new_app()
            check("quem canta em outra TV da mesma festa fica onde esta", on() == "Duda" and up() == ["Hugo", "Ana"], f"{on()} {up()}")
            ab.shutdown()
        finally:
            perf.shutdown()

    # sem internet, a fila guardada aceita a mesma troca de lugar, e ela sobe depois
    old = sc.CACHE
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        sc.CACHE = Path(td) / "cache"
        try:
            lib = sc.RemoteLibrary(sc.Http("127.0.0.1:18788"))
            lib.online = False
            lib._stale[("queue", (True,))] = [
                {"id": i, "position": i, "state": "singing" if i == 1 else "waiting", "song_id": 5, "singer": n, "playable": 1}
                for i, n in enumerate(("Ana", "Bia", "Caio", "Duda"), 1)]
            lib.requeue(1)
            lib.move(1, 0)
            lib.move(4, 1)
            got = [q["singer"] for q in lib.party_queue()["next"]]
            check("sem internet a ordem da fila muda aqui e fica anotada para o servidor",
                  got == ["Ana", "Duda", "Bia", "Caio"] and [i["method"] for i in lib.outbox.items] == ["requeue", "move", "move"], str(got))
        finally:
            sc.CACHE = old

    # na tela: nome ja selecionado, pergunta e botao Passar a vez
    from engine.library import Library
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        _mini_package(td / "pacotes" / "um", "Primeira", 8.0)
        lib = Library(td / "k.db", roots=[td / "pacotes"])
        lib.scan()
        sid = lib.songs()[0]["id"]
        for who in ("Ana com um nome bem comprido", "Beto", "Caio"):
            lib.enqueue(who, sid)
        lib.db.conn.close()
        got = _open_app(td, """
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
import json
def items(it): return [it] + [x for k in it.childItems() for x in items(k)]
def until(f, s=10.0):
    t = time.time()
    while time.time() - t < s and not f(): QCoreApplication.processEvents(); time.sleep(0.003)
def shown(text): return [t for t in items(win.contentItem()) if t.inherits("QQuickText") and t.isVisible() and t.property("text") == text]
def box(o):
    a, b = o.mapToScene(QPointF(0, 0)), o.mapToScene(QPointF(o.width(), o.height())); return [round(v) for v in (a.x(), a.y(), b.x(), b.y())]
def click(text):
    b = box(shown(text)[0]); QTest.mouseClick(win, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint((b[0] + b[2]) // 2, (b[1] + b[3]) // 2)); spin(0.2)
out = {}
ab.setSinger("Bia"); screen("library")
click("Cantar agora"); spin(0.3)
for c in "Ze": QTest.keyClick(win, c)
f = win.activeFocusItem(); out["nome"] = f.property("text"); QTest.keyClick(win, Qt.Key.Key_Escape); spin(0.3)
fit = []
for w, h in ((1100, 720), (1280, 720), (1920, 1080)):
    win.setWidth(w); win.setHeight(h); screen("queue"); spin(0.2)
    b, card = box(find("passTurn")), box(find("passTurn").parentItem().parentItem().parentItem())
    fit.append([card[1] <= box(shown("Chamar para cantar")[0].parentItem())[1], b[3] <= card[3], b[2] <= card[2], b, card])
out["botao"] = fit
click("Passar a vez"); out["passou"] = [q["singer"] for q in ab.queue]
ab.startNext(); until(lambda: perf.state == "ready"); perf.play(); spin(0.3); screen("queue")
dlg = find("cutDialog"); ab._state_at = 0
out["antes"] = [perf.state, dlg.property("opened")]
click("Chamar para cantar"); spin(0.4); out["pergunta"] = [dlg.property("opened"), dlg.property("title"), perf.state, perf.singer]
click("Deixar cantar"); spin(0.4); out["nao"] = [dlg.property("opened"), perf.state, perf.singer]
click("Chamar para cantar"); spin(0.4); perf.finishNow(); until(lambda: perf.state in ("finished", "error")); spin(0.4)
out["acabou"] = [dlg.property("opened"), win.property("current")]
print("VEZ", json.dumps(out))
""", db=td / "k.db")
    r = next((json.loads(ln.split(" ", 1)[1]) for ln in got if ln.startswith("VEZ ")), {})
    check("Cantar agora abre com o nome anterior selecionado: digitar substitui", r.get("nome") == "Ze", str(r.get("nome", got[-3:])))
    check("botao Passar a vez dentro do cartao, de 1100x720 a 1920x1080",
          len(r.get("botao", [])) == 3 and all(all(f[:3]) for f in r["botao"]), str(r.get("botao")))
    check("clicar em Passar a vez poe a pessoa seguinte na frente",
          r.get("passou") == ["Beto", "Ana com um nome bem comprido", "Caio"], str(r.get("passou")))
    check("na TV, a pergunta antes de cortar abre, aceita nao e some se a musica acabar",
          r.get("antes") == ["paused", False] and r.get("pergunta") == [True, "Parar a música de Beto?", "paused", "Beto"]
          and r.get("nao") == [False, "paused", "Beto"] and r.get("acabou") == [False, 2],
          str([r.get(k) for k in ("antes", "pergunta", "nao", "acabou")]))


def phone_checks() -> None:
    """Celular na festa de teste (23/12/2026): toque duplo, PIN por celular e dupla
    com um microfone so."""
    import http.client
    import tempfile
    import threading
    import engine.pin as pinmod
    from bridges.app_bridge import _Remote
    from engine.guest_server import GuestServer
    from engine.library import Library
    from engine.pin import PinGuard
    from engine.settings_store import SettingsStore
    print("\ncelular: toque duplo, PIN e dupla")
    real_default = pinmod.DEFAULT_FILE
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        pinmod.DEFAULT_FILE = td / "nao-existe.json"        # nunca o PIN desta maquina
        lib = Library(td / "k.db", roots=[])
        sid = lib.db.upsert_song(title="Musica", artist="A", content_hash="h", playable=1)[0]
        guard = PinGuard(SettingsStore(td / "s.json"))
        guard.change("", "2468")

        class App:                                  # so o que o _Remote usa
            pass
        app, seen = App(), []
        app.pin, app.lib, app._audio = guard, lib, App()
        app._audio.hasMic2 = False
        app._remoteRaw = App()
        app._remoteRaw.emit = lambda *a: seen.append(a)
        app.cut_question = lambda cut=None: {} if cut == 7 else {"id": 7, "title": "Parar?", "text": "x"}
        gs = GuestServer(lib, port=18794)
        gs.start()
        tok = lib.session["token"]

        def call(path: str, body: dict | None = None, phone: str = "127.0.0.1"):
            c = http.client.HTTPConnection("127.0.0.1", 18794, timeout=10, source_address=(phone, 0))
            c.request("POST" if body is not None else "GET", path, json.dumps({"s": tok, **body}) if body is not None else None,
                      {"Content-Type": "application/json"})
            r = c.getresponse()
            t = r.read().decode("utf-8")
            c.close()
            return r.status, json.loads(t) if t[:1] in "{[" else t

        def queue() -> list:
            return [q["id"] for q in lib.party_queue()["next"]]
        try:
            # 1. toque duplo em Pedir, com a TV respondendo devagar
            told, real = [], lib.enqueue
            gs.on_enqueue = told.append

            def slow(*a, **k):
                time.sleep(0.3)
                return real(*a, **k)
            lib.enqueue = slow
            got: list = []
            ts = [threading.Thread(target=lambda: got.append(call("/api/queue", {"name": "Ana", "song_id": sid, "partner": ""})))
                  for _ in range(3)]
            for t in ts:
                t.start()
                time.sleep(0.05)
            for t in ts:
                t.join()
            got.append(call("/api/queue", {"name": " ana ", "song_id": sid}))       # logo depois da resposta
            lib.enqueue = real
            ids = {r.get("id") for _, r in got}
            check("toque duplo em Pedir: um pedido, um aviso na TV e a mesma resposta",
                  [c for c, _ in got] == [200] * 4 and len(ids) == 1 and queue() == list(ids) and len(told) == 1, f"{ids} {queue()} {len(told)}")
            code, r = call("/api/queue", {"name": "Ana", "song_id": sid, "partner": "Bia"})
            check("a mesma musica em dupla e outro pedido", code == 200 and len(queue()) == 2, str(queue()))
            call("/api/withdraw", {"name": "Ana", "id": queue()[0]})
            code, r = call("/api/queue", {"name": "Ana", "song_id": sid})
            check("desistir e pedir de novo vale na hora", code == 200 and len(queue()) == 2 and r["id"] not in ids, str(queue()))
            for q in queue():
                lib.remove(q)
            for i in range(3):
                lib.enqueue("Caio", sid)
            a, b = (call("/api/queue", {"name": "Caio", "song_id": sid}) for _ in range(2))
            lib.remove(queue()[0])
            c = call("/api/queue", {"name": "Caio", "song_id": sid})
            check("pedido recusado nao fica guardado como resposta", [a[0], b[0], c[0]] == [400, 400, 200] and "error" in a[1], str([a, c[0]]))

            # 2. dupla com um microfone so
            code, r = call(f"/api/session?s={tok}")
            check("pagina sabe se a TV aceita dupla, e nao inventa quando o app nao diz", code == 200 and "duet" not in r, str(r))
            gs.can_duet = lambda: app._audio.hasMic2
            one = call(f"/api/session?s={tok}")[1]["duet"]
            app._audio.hasMic2 = True
            check("e a resposta acompanha a troca de microfone", [one, call(f"/api/session?s={tok}")[1]["duet"]] == [False, True])
            app._audio.hasMic2 = False
            gs.remote = _Remote(app)
            t = call("/api/remote/unlock", {"pin": "2468"})[1]["t"]
            code, r = call("/api/remote", {"t": t, "cmd": "sing", "arg": {"song_id": sid, "name": "Ana", "partner": "Bia"}})
            check("cantar agora em dupla sem o segundo microfone: o celular diz o motivo",
                  code == 400 and "microfone" in r["error"] and "PIN" not in r["error"] and not seen, f"{code} {r}")
            arg = {"song_id": sid, "name": "Ana", "asks": 1}
            code, r = call("/api/remote", {"t": t, "cmd": "sing", "arg": arg})
            code2, r2 = call("/api/remote", {"t": t, "cmd": "sing", "arg": {**arg, "force": 7}})
            check("chamar no meio de uma musica: a pergunta vai para o celular, e so o sim passa",
                  [code, r.get("ask", {}).get("id"), code2, "ask" in r2, len(seen)] == [200, 7, 200, False, 1], f"{r} {r2} {seen}")

            # 3. PIN por celular
            codes = [call("/api/remote/unlock", {"pin": ""}, "127.0.0.2") for _ in range(7)]
            ok = call("/api/remote/unlock", {"pin": "2468"}, "127.0.0.2")[0]
            check("Liberar sem digitar nao tranca", {c for c, _ in codes} == {403} and {r["error"] for _, r in codes} == {"Digite o PIN"} and ok == 200, f"{codes[-1]} {ok}")
            for path in ("/api/remote/unlock", "/api/ranking/reset", "/api/feedback/list") * 2:
                call(path, {"pin": "9999"}, "127.0.0.3")
            got = [call("/api/feedback/list", {"pin": "2468"}, p)[0] for p in ("127.0.0.3", "127.0.0.4")] + [guard.check("2468")[0]]
            check("um celular errando nao tranca os outros nem a TV", got == [403, 200, True], str(got))
        finally:
            gs.stop()
            pinmod.DEFAULT_FILE = real_default


def mute_checks() -> None:
    """Dupla com um microfone mudo (festa de teste, 23/12/2026): a nota de quem foi
    ouvido vale, e a TV avisa durante a musica."""
    import tempfile
    qt_app()
    from PySide6.QtCore import QCoreApplication
    from bridges import perform_bridge as pb
    from bridges.app_bridge import AppBridge
    from bridges.audio_bridge import AudioBridge
    from engine import package
    from engine.player import DemoPlayer
    from engine.session import NoSound, PerformSession, duet_scores
    from engine.settings_store import SettingsStore
    print("\ndupla com um microfone mudo")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        _mini_package(td / "pacotes" / "um", "Dupla", 8.0)
        pkg = package.load(td / "pacotes" / "um", 48000)

        def play(level1: float, level2: float, blocks2: bool = True) -> list:
            p = DemoPlayer(pkg.instrumental, pkg.guide, 48000, 480, speed=20, duet=True)
            tone = p._voice + p._voice2
            p._voice, p._voice2 = (tone * level1).astype(np.float32), (tone * level2).astype(np.float32)
            if not blocks2:
                p.queue2.put = lambda b: None              # aparelho que nem entrega audio
            ss = [PerformSession(pkg, p, 0.0, None, save=False), PerformSession(pkg, p, 0.0, None, save=False, source=p.queue2, tag="-2")]
            for s in ss:
                s.start()
            p.start()
            p.play()
            p.finished.wait(20)
            for s in ss:
                s.drain()
            p.close()
            return ss
        r1, r2, _ = duet_scores(*play(1.0, 0.0))
        r3, r4, _ = duet_scores(*play(0.0, 1.0))
        r5, r6, _ = duet_scores(*play(1.0, 1.0, blocks2=False))
        check("com um microfone mudo a outra pessoa tem a nota dela, seja qual for o mudo",
              r1["total"] > 60 and r2.get("silent") and r4["total"] > 60 and r3.get("silent") and r5["total"] > 60 and r6.get("silent")
              and not any("silent" in r for r in (r1, r4, r5)), str([r.get("total") for r in (r1, r2, r3, r4, r5, r6)]))
        r1, r2, _ = duet_scores(*play(1.0, 0.004))
        check("microfone que so pega o barulho da sala nao e mudo: vale a nota que tiver", "silent" not in r2, str(r2["total"]))
        try:
            duet_scores(*play(0.0, 0.0))
            both = "deu nota"
        except NoSound as e:
            both = str(e)
        check("com os dois mudos, erro com motivo", "nenhum som" in both, both)

        # no app: so quem foi ouvido entra no ranking
        store = SettingsStore(td / "s.json")
        audio = AudioBridge(store, demo=True)
        perf = pb.PerformBridge(audio, td / "pacotes" / "um")
        ab = AppBridge(audio, perf, store, db_path=td / "k.db", port=18787, offline=True)
        ab.lib.roots = [td / "pacotes"]
        ab.lib.scan()
        ab._demo = False                                    # grava a nota, neste banco de teste
        sid = next(s["id"] for s in ab.lib.songs() if s["title"] == "Dupla")     # ao abrir, o app tambem acha a de preparado/

        class Half(DemoPlayer):                             # so a primeira pessoa tem microfone
            mute = 2

            def __init__(self, *a, **k):
                super().__init__(*a, **{**k, "speed": 20})
                tone = self._voice + self._voice2
                self._voice, self._voice2 = tone * (self.mute != 1), tone * (self.mute != 2)
        old, pb.DemoPlayer = pb.DemoPlayer, Half
        try:
            out = []
            for Half.mute, a, b in ((2, "Ana", "Bia"), (1, "Caio", "Duda")):
                ab.sing(sid, a, b)
                seen = set()
                t = time.time()
                while time.time() - t < 20 and perf.state not in ("finished", "error"):
                    QCoreApplication.processEvents()
                    if perf.state == "ready":
                        perf.play()
                    if perf.state == "playing":
                        perf.tick()
                        seen.add(perf.micWarning)
                    time.sleep(0.002)
                for _ in range(20):
                    QCoreApplication.processEvents()
                    time.sleep(0.01)
                out.append([perf.state, sorted(seen), ab.result.get("silent", False), ab.result["duet"]["silent2"],
                            ab.resultInfo["rank"] > 0, ab.resultInfo["rank2"] > 0])
            names = sorted(r["name"] for r in ab.lib.ranking(session_only=True))
            check("a TV avisa durante a musica de quem e o microfone mudo", [o[1] for o in out] == [["", f"Não ouço o microfone de {n}. Veja se está ligado."] for n in ("Bia", "Caio")], str(out))
            check("no fim, a nota e de quem foi ouvido, e so essa pessoa entra no ranking",
                  [[o[0]] + o[2:] for o in out] == [["finished", False, True, True, False], ["finished", True, False, False, True]]
                  and names == ["Ana", "Duda"], f"{out} {names}")
        finally:
            pb.DemoPlayer = old
            perf.shutdown()
            ab.shutdown()

        # na tela
        got = _open_app(td, f"""
import json
import bridges.perform_bridge as pb
def items(it): return [it] + [x for k in it.childItems() for x in items(k)]
def texts(): return [t.property("text") for t in items(win.contentItem()) if t.inherits("QQuickText") and t.isVisible()]
def until(f, s=15.0):
    t = time.time()
    while time.time() - t < s and not f(): QCoreApplication.processEvents(); time.sleep(0.002)
class Half(pb.DemoPlayer):
    def __init__(self, *a, **k): super().__init__(*a, **k); self._voice = self._voice + self._voice2; self._voice2 = self._voice2 * 0
pb.DemoPlayer = Half
out = {{}}; os.environ["KARAOKE_DEMO_SPEED"] = "4"          # 5 s de musica em 1,25 s
perf.setSinger("Ana"); perf.setSinger2("Beatriz"); perf.loadFrom({str(td / "pacotes" / "um")!r}); screen("perform"); until(lambda: perf.state in ("ready", "error"))
pill = find("micWarning"); perf.play(); t0 = time.time()
until(lambda: pill.isVisible()); out["aviso"] = [round(time.time() - t0, 1), [t for t in texts() if "microfone de" in t]]
a = pill.mapToScene(QPointF(0, 0)); out["cabe"] = a.x() >= 0 and a.x() + pill.width() <= win.width()
out["caixa"] = find("speakerWarning").isVisible()
until(lambda: perf.state in ("finished", "error")); until(lambda: False, 2.5)
tx = texts(); out["nota"] = [perf.state, find("muteNote").isVisible(), [t for t in tx if t in ("sem nota", "Dupla") or "nota é só" in t], win.property("current")]
out["numero"] = max([int(t) for t in tx if t.isdigit()] or [0])
print("MUDO", json.dumps(out))
""")
    r = next((json.loads(ln.split(" ", 1)[1]) for ln in got if ln.startswith("MUDO ")), {})
    check("aviso na tela depois de 5 s, com o nome, sem tapar a letra nem sair da tela",
          1.1 <= r.get("aviso", [0])[0] <= 2 and r["aviso"][1] == ["Não ouço o microfone de Beatriz. Veja se está ligado."] and r["cabe"] and not r["caixa"],
          str(r.get("aviso", got[-3:])))
    check("tela da nota diz de quem e a nota", r.get("nota") == ["finished", True, ["sem nota", "O microfone de Beatriz não trouxe som: a nota é só de Ana"], 2]
          and r.get("numero", 0) > 60, f"{r.get('nota')} {r.get('numero')}")


class _Board:
    """Faz as vezes do sounddevice: aparelhos que somem e voltam, e duas pessoas que
    cantam na hora em que a musica chega ao ouvido delas. Quem faz o tempo andar e o
    teste (step): nada depende da velocidade da maquina."""

    class PortAudioError(Exception):
        pass

    def __init__(self, voices: list, lags: dict) -> None:
        self.voices, self.lag = voices, lags             # nome -> atraso do aparelho, em s
        self.rate = {}                                   # nome -> taxa, quando nao e 48 kHz
        self.plugged, self.seen = set(lags), list(lags)
        self.streams, self.scans, self.unsafe, self.hold = [], 0, 0, 0.0
        board = self

        class Stream:
            def __init__(self, samplerate, blocksize, dtype, channels, device, callback) -> None:
                self.names = [board.seen[i] for i in (device if isinstance(device, tuple) else [device])]
                if not board.plugged.issuperset(self.names):
                    raise board.PortAudioError("Error opening Stream: Invalid device [PaErrorCode -9996]")
                lat = tuple(board.lag[n] for n in self.names)
                self.latency = lat if len(lat) == 2 else lat[0]
                self.hop, self.callback, self.on, self.closed = blocksize, callback, False, False
                board.streams.append(self)

            def start(self) -> None:
                self.on = True

            def stop(self) -> None:
                self.on = False

            def abort(self) -> None:
                time.sleep(board.hold)                   # driver que demora a soltar
                self.on = False

            def close(self) -> None:
                self.closed = True
        self.Stream = self.InputStream = Stream

    def query_hostapis(self) -> tuple:
        return ({"name": "MME", "default_input_device": next((i for i, n in enumerate(self.seen) if "Mic" in n), -1),
                 "default_output_device": next((i for i, n in enumerate(self.seen) if "Mic" not in n), -1)},)

    def query_devices(self) -> list:
        return [{"name": n, "hostapi": 0, "max_input_channels": int("Mic" in n), "max_output_channels": 2 * ("Mic" not in n),
                 "default_samplerate": self.rate.get(n, 48000), "default_low_input_latency": self.lag[n],
                 "default_low_output_latency": self.lag[n]} for n in self.seen]

    def _terminate(self) -> None:
        self.unsafe += any(not s.closed for s in self.streams)     # com audio aberto, derruba o app

    def _initialize(self) -> None:
        self.scans += 1
        self.seen = [n for n in self.lag if n in self.plugged]

    def opened(self) -> int:
        return sum(not s.closed for s in self.streams)

    def step(self, blocks: int = 1) -> None:
        from types import SimpleNamespace
        ok = SimpleNamespace(input_overflow=False)
        for _ in range(blocks):
            now = [(s, s.callback.__self__, s.callback.__self__._pos) for s in self.streams
                   if s.on and not s.closed and self.plugged.issuperset(s.names)]
            for s, p, pos in now:
                ear = pos - round((p.latency_out_s + self.lag[s.names[0]]) * p.samplerate)
                mic = np.zeros((s.hop, 1), np.float32)
                sung = self.voices[len(s.names) == 1][max(0, ear):max(0, ear + s.hop)]
                if len(sung) == s.hop:
                    mic[:, 0] = sung
                if len(s.names) == 2:
                    s.callback(mic, np.zeros((s.hop, p.mix.channels), np.float32), s.hop, None, ok)
                else:
                    s.callback(mic, s.hop, None, ok)


def sound_checks() -> None:
    """Som que para no meio da musica e frases de erro (festa de teste, 23/12/2026):
    a tela congelava em "tocando", sem dizer nada, e o erro da placa saia em ingles."""
    import re
    import tempfile
    qt_app()
    from PySide6.QtCore import QCoreApplication
    from bridges import perform_bridge as pb
    from bridges.app_bridge import AppBridge
    from bridges.audio_bridge import AudioBridge
    from engine import devices, downloader, package, plain, player
    from engine.guest_server import GuestServer
    from engine.library import Library
    from engine.open_library import GuestFetcher
    from engine.server_client import OfflineError, ServerError
    from engine.settings_store import SettingsStore
    print("\nsom que para e erros em portugues")

    # as duas vozes continuam no tempo delas: cada amostra "cantada" e o proprio instante
    hop, clock = 480, np.arange(48000 * 8, dtype=np.float32)
    lags = {"Mic 1": 0.02, "Caixa": 0.03, "Mic 2": 0.04, "Mic lento": 0.09, "Mic rapido": 0.0, "Fone": 0.05}
    real = player.sd, devices.sd, player.SOUND_GONE_S, pb.SOUND_GONE_S, devices.RELEASE_S

    def misplaced(mic: str, out: str, cut: str) -> list[int]:
        """Toca 1 s, tira um aparelho por 0,6 s, volta pelos aparelhos dados e toca mais 1 s.
        Devolve, por microfone, quantos blocos ficaram fora do lugar e quantos vieram depois do ultimo deles."""
        b = player.sd = devices.sd = _Board([clock, clock], lags)
        names = b.seen
        old = player.Player(clock[:, None] * 0, 48000, 0, 1, hop, in_device2=2)
        old.start()
        old.play()
        b.step(100)
        b.plugged.discard(cut)
        b.step(60)
        old.close()
        b.plugged.add(cut)
        new = player.Player(old.mix, 48000, names.index(mic), names.index(out), hop, in_device2=2)
        new.start()
        new.take_over(old)
        new.play()
        b.step(100)
        got = []
        for q, lag in ((new.queue, 0.05), (new.queue2, 0.07)):      # atraso de cada voz no comeco da musica
            at = [float(x[0]) for x in q.queue]
            bad = [m for m, v in enumerate(at) if m >= 7 and v != m * hop - round(lag * 48000)]
            got += [len(bad), len(at) - 1 - max(bad, default=0)]
        return got
    try:
        same, slow, fast = misplaced("Mic 1", "Caixa", "Caixa"), misplaced("Mic lento", "Fone", "Caixa"), misplaced("Mic rapido", "Caixa", "Caixa")
        lone = misplaced("Mic 1", "Caixa", "Mic 2")
        check("depois da volta cada voz continua no tempo dela, no mesmo aparelho ou em outro",
              same[0] == slow[0] == 0 and fast[0] == 2 and all(r[2] <= 31 and min(r[1], r[3]) >= 65 for r in (same, slow, fast)), f"{same} {slow} {fast}")
        check("microfone 2 que some e volta tambem se acerta com a musica", lone[0] == 0 and 58 <= lone[2] <= 62 and lone[3] >= 95, str(lone))

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            import soundfile as sf
            td = Path(td)
            song = _mini_package(td / "pacotes" / "um", "Melodia", 10.0)
            midi = np.repeat([57, 61, 64, 59, 62, 66, 60, 57, 63, 58], 100).astype(float)      # uma nota por segundo
            midi[np.arange(1000) % 100 >= 90] = np.nan
            f = np.repeat(np.nan_to_num(440 * 2 ** ((midi - 69) / 12)), 441)
            tone = 0.2 * np.sin(2 * np.pi * np.cumsum(f) / 44100) * (f > 0)
            sf.write(str(song / "vocals.wav"), np.column_stack([tone, tone]), 44100, subtype="FLOAT")
            np.savez(song / "reference.npz", hop=0.01, midi=midi, rms=np.where(np.isnan(midi), 0.0, 0.1))
            voice = package.load(song, 48000).guide.mean(axis=1).astype(np.float32)
            board = player.sd = devices.sd = _Board([voice, voice], lags)
            for n in ("Mic lento", "Mic rapido", "Fone"):
                board.plugged.discard(n)
            board._initialize()
            player.SOUND_GONE_S = pb.SOUND_GONE_S = 0.3
            store = SettingsStore(td / "s.json")
            store.set_last(hostapi="MME", input_key="MME|Mic 1", output_key="MME|Caixa", input2_key="MME|Mic 2", difficulty="dificil")
            audio = AudioBridge(store)
            perf = pb.PerformBridge(audio, song)
            told: list = []
            perf.notice.connect(told.append)

            def run(until, s: float = 20.0, step: int = 4) -> bool:
                t = time.time()
                while time.time() - t < s and not until():
                    if perf.state != "finishing":            # a placa daqui corre mais que a conta da nota
                        board.step(step)
                    QCoreApplication.processEvents()
                    if perf.state == "playing":
                        perf.tick()
                    time.sleep(0.001)
                return until()

            def begin(second: str = "Bia") -> None:
                perf.setSinger("Ana")
                perf.setSinger2(second)
                perf.loadFrom(str(song))
                run(lambda: perf.state in ("ready", "error"))
                perf.play()

            def note() -> list:
                run(lambda: perf.state in ("finished", "error"))
                r = perf._result
                return [r.get("total", 0), r.get("duet", {}).get("r2", {}).get("total", 0)]
            begin()
            whole = note()

            begin()
            run(lambda: perf.time > 3)
            t = time.time()
            run(lambda: time.time() - t > 0.2, step=0)                   # engasgo curto da placa
            time.sleep(0.45)                                             # computador inteiro parado
            perf.tick()
            perf.tick()
            run(lambda: perf.time > 4)
            check("engasgo curto, ou o computador parado por um instante, nao pausa a musica", perf.state == "playing" and perf.time > 4, perf.state)
            board.plugged -= {"Caixa"}
            t, at = time.time(), perf.time
            run(lambda: perf.state != "playing", 5)
            took = time.time() - t
            check("som que para pausa a musica e diz o que fazer, no lugar de congelar em silencio",
                  perf.state == "paused" and 0.5 < took < 1.5 and "cabo" in perf.soundLost and "Continuar" in perf.soundLost, f"{took:.1f} s: {perf.soundLost}")
            scans = board.scans
            check("Continuar sem o aparelho nao conta 3, 2, 1: diz o que falta e segue parada",
                  not perf.reopen() and perf.state == "paused" and board.scans == scans + 1 and board.opened() == 0
                  and perf.soundLost == "Não achei o microfone ou a saída de som. Confira os cabos e a escolha em Configurações > Microfone. Depois, toque em Continuar.", perf.soundLost)
            board.plugged |= {"Caixa"}
            lags["Caixa"] = 0.08                                         # voltou com outro atraso
            back = perf.reopen()
            check("com o aparelho de volta, continua do ponto em que parou", back and perf.state == "paused" and perf.soundLost == "" and abs(perf._player.heard_time() - at) < 0.2
                  and board.opened() == 2 and board.unsafe == 0 and not told, f"{at:.2f} s e {perf._player.heard_time():.2f} s, {board.opened()} abertos")
            perf.play()
            again = note()
            check("a nota das duas pessoas vale como se o som nao tivesse parado", min(whole) > 80 and max(abs(a - b) for a, b in zip(whole, again)) <= 3, f"{whole} e {again}")

            # so o microfone 2
            lags["Caixa"] = 0.03
            player.SOUND_GONE_S = pb.SOUND_GONE_S = 0.1                  # a musica daqui anda umas 10 vezes mais rapido
            begin()
            run(lambda: perf.time > 3)
            board.plugged -= {"Mic 2"}
            run(lambda: perf.micWarning != "", 5)
            check("microfone 2 que some e avisado, e a musica segue",
                  perf.state == "playing" and perf.micWarning == "O microfone de Bia desligou. Ligue de novo, pause e continue.", perf.micWarning)
            perf.togglePause()
            alone = perf.reopen()
            perf.play()
            at = perf.time
            run(lambda: perf.time > at + 1)
            board.plugged |= {"Mic 2"}
            perf.togglePause()
            both = perf.reopen()
            perf.play()
            opened, r = board.opened(), note()
            check("sem ele da para continuar, e quando volta a nota da pessoa segue contando",
                  alone and both and opened == 2 and abs(r[0] - whole[0]) <= 1 and 55 < r[1] < whole[1], f"{r}, inteira {whole}")
            player.SOUND_GONE_S = pb.SOUND_GONE_S = 0.3

            # outro aparelho no lugar; driver que demora; recomecar
            begin("")
            run(lambda: perf.time > 2)
            board.plugged -= {"Caixa"}
            board.plugged |= {"Fone"}
            run(lambda: perf.state == "paused", 5)
            board.hold, devices.RELEASE_S = 0.8, 0.1
            t = time.time()
            busy = perf.reopen()
            took, said = time.time() - t, perf.soundLost
            time.sleep(0.9)
            board.hold, ok = 0.0, perf.reopen()
            check("aparelho que demora a soltar nao trava a tela", not busy and took < 0.6 and "ainda está soltando" in said and board.unsafe == 0, f"{took:.2f} s: {said}")
            check("se o som volta por outro aparelho, a tela diz qual", ok and told == ["O som voltou por outro aparelho: Fone"], str(told))
            board.plugged -= {"Fone"}
            board.rate["Fone"] = board.rate["Mic 1"] = 44100
            perf.play()
            run(lambda: perf.state == "paused", 5)
            board.plugged |= {"Fone"}
            other = perf.reopen()
            check("se so volta em outra taxa, explica as duas saidas",
                  not other and "toque em Continuar" in perf.soundLost and "toque em Recomeçar" in perf.soundLost and "Depois" not in perf.soundLost, perf.soundLost)
            perf.restart()
            run(lambda: perf.state in ("ready", "error"))
            check("Recomecar procura os aparelhos e abre pelo que ha", perf.state == "ready" and board.unsafe == 0 and board.opened() == 1, perf.error)
            perf.play()
            run(lambda: perf.time > 1)
            board.plugged.clear()
            run(lambda: perf.state == "paused", 5)
            board.hold = 0.8
            t = time.time()
            perf.finishNow()
            run(lambda: perf.state in ("finished", "error"), 5)
            check("com o som parado ainda da para encerrar e ver a nota", perf.state == "finished" and time.time() - t < 0.7, f"{perf.state} {perf.error}")
            time.sleep(0.9)
            perf.loadFrom(str(song))
            run(lambda: perf.state == "error", 5)
            check("musica que nao abre por causa do som diz o que fazer", perf.error.startswith("Não achei o microfone ou a saída de som.") and perf.error.endswith("toque em Recomeçar."), perf.error)
            perf.shutdown()
            time.sleep(1.0)

            # frases: nada em ingles, e sempre o que fazer
            english = re.compile(r"\b(error|device|stream|invalid|file|open|failed|connection|not|the)\b", re.I)
            tellings = [plain.sound(e, "toque em Recomeçar") for e in
                        [board.PortAudioError(f"Error opening Stream: Device unavailable [PaErrorCode {c}]") for c in (-9985, -9993, -9996, -9997, -9998, -9999, -9992)]
                        + [board.PortAudioError("Error opening Stream", -9999, (13, -2147024891, "Access is denied")), ValueError("No input device")]]
            check("todo erro de som vira frase com o que fazer, e o codigo fica no fim",
                  all(not english.search(t) and "Depois, toque em Recomeçar." in t for t in tellings) and all(re.search(r"\(código -99\d\d\)$", t) for t in tellings[:-1])
                  and len(set(tellings)) >= 5, str(tellings))
            broken = _mini_package(td / "ruins" / "zip", "Ruim")
            (broken / "reference.npz").write_bytes(b"isto nao e um npz")
            wav = _mini_package(td / "ruins" / "wav", "Ruim")
            (wav / "instrumental.wav").write_bytes(b"isto nao e um wav")
            short = _mini_package(td / "ruins" / "falta", "Ruim")
            (short / "notes.json").unlink()
            says = []
            for d in (broken, wav, short):
                try:
                    package.load(d, 48000)
                except Exception as e:
                    says.append(plain.song(e))
            says += [plain.song(OfflineError("servidor fora do alcance (código 10061)")), plain.song(ServerError("servidor recusou (500): x"))]
            check("musica com defeito ou servidor fora: frase com o que fazer", len(says) == 5 and all("scolha outra" in s and not english.search(s.split(" (")[0]) for s in says), str(says))
            check("busca fora do ar, sem cota e sem endereco: so o motivo, uma vez",
                  [plain.search(e) for e in ([], ["YouTube: Remote end closed connection without response"] * 2, ["YouTube: quotaExceeded"], ["YouTube: YouTube sem endereco da API"])]
                  == [[], ["A busca está fora do ar agora. Tente daqui a pouco ou escolha uma música da lista."],
                      ["A busca de hoje acabou, ela tem um limite por dia. Escolha uma música da lista."], ["Falta o endereço da busca, em Configurações > Músicas."]])
            down = [plain.download(t) for t in ("API do YouTube indisponivel em http://localhost:8090 (timed out)", "video indisponivel nesta regiao", "resultado expirou; busque de novo")]
            check("musica que nao baixa: motivo curto em portugues", down == ["o serviço que baixa as músicas não respondeu; tente daqui a pouco", "não consegui baixar esta versão; tente outra", "resultado expirou; busque de novo"], str(down))

            # na busca de verdade, na TV e no celular
            class Out:
                name = "youtube"

                def search(self, q, limit=12):
                    raise RuntimeError("Remote end closed connection without response")

            class Reg:
                def searchable(self):
                    return [Out()]
            dl = downloader.Downloader()
            dl.reg = Reg()
            fetcher = GuestFetcher(dl, lambda p: None)
            shut = GuestFetcher(dl, lambda p: None)
            shut.enabled = False
            ab = AppBridge(audio, perf, store, db_path=td / "k.db", port=18790, offline=True)
            ab.dl = dl
            ab.remoteSearch("qualquer")
            run(lambda: not ab.remoteBusy, 5)
            down = "A busca está fora do ar agora. Tente daqui a pouco ou escolha uma música da lista."
            check("na TV e no celular, busca fora do ar mostra o motivo no lugar de \"nada encontrado\"",
                  ab.remoteError == down and "Avisos" not in ab.remoteNote and fetcher.search("x") == ([], [down]) and shut.search("x")[1][0].startswith("O anfitrião desligou"), ab.remoteError)
            one = GuestServer(Library(td / "k2.db", roots=[]), port=18791)
            two = GuestServer(one.lib, port=18791)
            one.start()
            two.start()
            one.stop()
            check("app aberto duas vezes: a tela diz isso", not two.running and "já está em uso" in two.error and "duas vezes" in two.error, two.error)
            ab.shutdown()

            # na tela da TV
            got = _open_app(td, f"""
import json
import numpy as np
from test_client import _Board
from engine import devices, player
import bridges.perform_bridge as pb
def items(it): return [it] + [x for k in it.childItems() for x in items(k)]
def texts(): return [t.property("text") for t in items(win.contentItem()) if t.inherits("QQuickText") and t.isVisible() and t.property("text")]
player.sd = devices.sd = board = _Board([np.zeros(1)] * 2, {{"Mic 1": 0.02, "Caixa": 0.03}})
player.SOUND_GONE_S = pb.SOUND_GONE_S = 0.3
audio._demo = False; audio.rescan()
def until(f, s=8.0):
    t = time.time(); t0 = t
    while time.time() - t < s and not f():
        now = time.time()
        if now - t0 >= 0.01: board.step(int((now - t0) / 0.01)); t0 += int((now - t0) / 0.01) * 0.01
        QCoreApplication.processEvents(); time.sleep(0.002)
    return f()
def panel(): return [t for t in texts() if t in ("O som parou", "Pausado", "Continuar", "Encerrar e ver nota", "Recomeçar", "3", "2", "1") or "toque em" in t or "Espaço" in t or "cabo" in t]
out = {{}}; go = lambda: ab.remoteCommand.emit("resume", {{}})       # o Continuar do celular, que e o mesmo da TV
perf.setSinger("Ana"); perf.setSinger2(""); screen("perform"); perf.loadFrom({str(song)!r}); until(lambda: perf.state in ("ready", "error"))
go(); until(lambda: perf.state == "playing"); until(lambda: perf.time > 0.5)
perf.togglePause(); until(lambda: False, 0.2); out["pausa"] = panel(); go(); until(lambda: perf.state == "playing")
board.plugged.discard("Caixa"); until(lambda: perf.state == "paused"); until(lambda: False, 0.3); out["parou"] = panel(); out["celular"] = ab._remote_state()["error"]
go(); until(lambda: False, 0.4); out["ainda nao"] = panel()
board.plugged.add("Caixa"); go(); until(lambda: False, 0.3); out["voltou"] = panel()
until(lambda: perf.state == "playing"); at = perf.time; until(lambda: perf.time > at + 0.3); out["segue"] = [perf.state, perf.time > at, ab._remote_state()["error"]]
print("SOM", json.dumps(out))
""")
        r = next((json.loads(ln.split(" ", 1)[1]) for ln in got if ln.startswith("SOM ")), {})
        buttons = ["Continuar", "Encerrar e ver nota", "Recomeçar"]
        check("na TV: pausa comum como antes, e som parado com titulo, motivo e os mesmos botoes",
              r.get("pausa") == ["Pausado", "Espaço para continuar"] + buttons and r["parou"][:2] == ["O som parou", pb.SOUND_LOST]
              and r["parou"][2:] == buttons and r["celular"] == "O som parou. " + pb.SOUND_LOST,
              str(r.get("parou", got[-3:])))
        check("na TV: sem o aparelho nao ha contagem; com ele, conta e a musica segue",
              r.get("ainda nao", [])[:1] == ["O som parou"] and "Não achei" in r["ainda nao"][1] and r["ainda nao"][2:] == buttons
              and r["voltou"] == ["3"] and r["segue"] == ["playing", True, ""], f"{r.get('ainda nao')} {r.get('voltou')} {r.get('segue')}")
    finally:
        player.sd, devices.sd, player.SOUND_GONE_S, pb.SOUND_GONE_S, devices.RELEASE_S = real


class _Room(_Board):
    """A mesma placa falsa, numa sala: a caixa toca a musica e a voz juntas, e o microfone
    ouve as duas com atraso e eco. music=0: a caixa esta desligada, so ha a voz."""

    def __init__(self, voice, lags: dict, late_s: float = 0.09, music: float = 1.0) -> None:
        super().__init__([voice, voice], lags)
        n = 6000
        self.echo = np.random.default_rng(3).normal(0, 0.03, n) * np.exp(-np.arange(n) / 1500.0)
        self.echo[0] = 1.0
        self.late, self.music = int(late_s * 48000), music
        self.air, self.at, self.back = np.zeros(48000 * 400), 0, 0.0

    def step(self, blocks: int = 1) -> None:
        from scipy.signal import fftconvolve
        from types import SimpleNamespace
        ok = SimpleNamespace(input_overflow=False)
        for _ in range(blocks):
            for s in [s for s in self.streams if s.on and not s.closed]:
                p, n = s.callback.__self__, self.at
                pos, hop, out = p._pos, s.hop, np.zeros((s.hop, p.mix.channels), np.float32)
                playing = not p.paused
                s.callback(self.air[n:n + hop, None].astype(np.float32), out, hop, None, ok)
                x = self.music * out.mean(axis=1).astype(float)
                if playing:
                    alone = np.zeros_like(out)
                    p.mix.read(pos, alone)
                    self.back = max(self.back, float(np.abs(out - alone).max()))      # o que saiu alem da musica
                    v = self.voices[0][pos:pos + hop]
                    x[:len(v)] += v
                y = fftconvolve(x, self.echo)
                self.air[n + self.late:n + self.late + len(y)] += y
                self.at += hop


def room_checks() -> None:
    """O microfone ouve a caixa de som, com a musica e a voz juntas (24/12/2026): a musica
    e descontada, e a nota e so da voz. Desligado, nada muda."""
    import tempfile
    qt_app()
    import soundfile as sf
    from PySide6.QtCore import QCoreApplication
    import yin
    from bridges import perform_bridge as pb
    from bridges.audio_bridge import AudioBridge
    from engine import devices, package, player, unmix
    from engine.realtime import window_for
    from engine.settings_store import SettingsStore
    print("\nouvir a caixa de som e descontar a musica")

    # ---- as contas, contra as do programa
    from scipy.linalg import solve_toeplitz
    rng = np.random.default_rng(1)
    r = np.exp(-np.arange(2000) / 40.0) * np.cos(np.arange(2000) / 7.0)
    r[0] *= 1.001
    p = np.convolve(rng.normal(0, 1, 2000), np.ones(5), "same")
    a, b = solve_toeplitz(r, p), unmix.solve(r, p, 1e-6, 400)
    check("o filtro sai igual ao da conta exata", np.linalg.norm(a - b) < 1e-3 * np.linalg.norm(a), f"{np.linalg.norm(a - b) / np.linalg.norm(a):.1e}")
    x = np.concatenate([tone(m, 0.5, 48000, 0.1, 40) for m in (45, 57, 64, 71)] + [rng.normal(0, 0.02, 9600), np.zeros(9600)]).astype(np.float32)
    det = yin.StreamingPitch(sr=48000, window=window_for(48000), hop=480, rms_gate=yin.RMS_GATE)
    det.push(x)
    det.poll()
    (m1, r1), (m2, r2) = det.to_arrays(conf_min=0.5), unmix.contour(x, 48000, 480, yin.RMS_GATE)
    check("a altura medida em bloco e a mesma do detector", len(m1) == len(m2) and np.array_equal(np.isnan(m1), np.isnan(m2))
          and np.nanmax(np.abs(m1 - m2)) < 1e-6 and np.allclose(r1, r2), f"{len(m1)} e {len(m2)} quadros")

    lags = {"Mic 1": 0.02, "Caixa": 0.03, "Mic 2": 0.04}
    real = player.sd, devices.sd
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            # 26 s com bateria e acordes, um lado diferente do outro; canto de 5 s em diante, com 4 s de solo
            td, sr, secs = Path(td), 44100, 26
            song = _mini_package(td / "pacotes" / "um", "Banda", float(secs))
            at = np.arange(sr * secs) / sr
            chord = lambda notes: sum(np.sign(np.sin(2 * np.pi * 440 * 2 ** ((k - 69) / 12) * at)) for k in notes) * 0.02
            bars = (at // 2).astype(int) % 2 == 0
            drums = rng.normal(0, 0.25, len(at)) * np.exp(-(at % 0.5) * 18)
            left = np.where(bars, chord((45, 52, 57)), chord((43, 50, 59))) + drums
            right = np.where(bars, chord((45, 57, 64)), chord((43, 55, 62))) + 0.7 * drums
            sf.write(str(song / "instrumental.wav"), np.column_stack([left, right]), sr, subtype="FLOAT")
            tune = np.repeat([0] * 5 + [57, 61, 64, 59, 62, 66, 60, 57] + [0] * 4 + [63, 58, 61, 64, 57, 59, 62, 60, 57], 100).astype(float)
            tune[(tune == 0) | (np.arange(len(tune)) % 100 >= 88)] = np.nan
            f = np.repeat(np.nan_to_num(440 * 2 ** ((tune - 69) / 12)), sr // 100)
            ph = 2 * np.pi * np.cumsum(f) / sr
            sung = 0.12 * sum(np.sin(k * ph) / k for k in range(1, 6)) * (f > 0)
            sf.write(str(song / "vocals.wav"), np.column_stack([sung, sung]), sr, subtype="FLOAT")
            np.savez(song / "reference.npz", hop=0.01, midi=tune, rms=np.where(np.isnan(tune), 0.0, 0.1))
            (song / "notes.json").write_text(json.dumps([{"start": float(s), "end": s + 0.88, "midi": float(tune[s * 100])}
                                                         for s in range(secs) if not np.isnan(tune[s * 100])]), encoding="utf-8")
            voice = package.load(song, 48000).guide.mean(axis=1).astype(np.float32)
            store = SettingsStore(td / "s.json")
            store.set_last(hostapi="MME", input_key="MME|Mic 1", output_key="MME|Caixa", difficulty="dificil")
            player.sd = devices.sd = _Room(voice, lags)          # os aparelhos sao lidos ao abrir
            audio = AudioBridge(store)
            perf = pb.PerformBridge(audio, song)
            told: list = []
            perf.notice.connect(told.append)

            def sing(who, on: bool, **how) -> dict:
                board = player.sd = devices.sd = _Room(who, lags, **how)
                perf.setRoomOn(on)
                perf.setSinger("Ana")
                perf.loadFrom(str(song))
                t = time.time()
                while perf.state not in ("finished", "error") and time.time() - t < 60:
                    if perf.state == "ready":
                        perf.play()
                    if perf.state != "finishing" and (not perf._player or perf._player.queue.qsize() < 40):
                        board.step(4)                        # a placa daqui nao corre na frente da conta
                    QCoreApplication.processEvents()
                    if perf.state == "playing":
                        perf.tick()
                return {**perf._result, "back": board.back, "state": perf.state + perf.error, "live": perf._result.get("live_estimate", -1)}
            check("a opcao vem desligada", not perf.roomOn)
            clean = sing(voice, False, music=0.0)
            heard, mute = sing(voice, True), sing(voice * 0, True)
            off = sing(voice * 0, False)
            check("com a caixa tocando junto, a nota e a mesma da voz sozinha", heard["state"] == "finished" and abs(heard["total"] - clean["total"]) <= 6
                  and not told, f"{heard.get('total')} e {clean['total']} {told}")
            check("a nota ao vivo tambem acompanha", abs(heard["live"] - clean["live"]) <= 15, f"{heard['live']} e {clean['live']}")
            check("o atraso da caixa e medido pela propria musica", heard["room"]["found"] and abs(heard["room"]["delay_ms"] - 90) <= 3, str(heard.get("room")))
            check("quem fica calado nao ganha a nota da musica", mute["total"] <= 12, f"{mute['total']} (sem o desconto: {off['total']})")
            check("ouvindo a caixa, o retorno do microfone fica mudo; fora disso ele toca", heard["back"] == 0 and off["back"] > 0.01, f"{heard['back']:.3f} e {off['back']:.3f}")
            check("desligado, a gravacao da nota nao muda de formato", "room" not in off and "room" not in clean)
            alone = sing(voice, True, music=0.0)
            check("sem a musica no microfone, vale o jeito comum, com aviso", not alone["room"]["found"] and abs(alone["total"] - clean["total"]) <= 2
                  and len(told) == 1 and "caixa" in told[0], f"{alone['total']} e {clean['total']} {told}")
            check("a escolha fica guardada", SettingsStore(td / "s.json").last("room") is True and pb.PerformBridge(audio, song).roomOn)
            perf.shutdown()

            out = _open_app(td, """
screen("settings")
win.findChild(QObject, "settingsTabs").parentItem().parentItem().setProperty("tab", 1); spin(0.3)
b, r, p = find("roomButton"), find("roomReport"), find("roomPanel")
print("ANTES", b.property("text"), p.isVisible() and p.property("width") > 300 and p.property("height") > 100)
b.clicked.emit(); spin(0.2)
print("DEPOIS", b.property("text"), store.last("room"), r.isVisible())
perf._say_room({"found": True, "delay_ms": 88.4, "clipped": 0.0}); spin(0.2)
print("CONTOU", r.isVisible(), "88 ms" in r.property("text"))
""")
            check("a opcao aparece em Configuracoes, liga com um clique e conta como foi", "ANTES Desligado True" in out and "DEPOIS Ligado True False" in out
                  and "CONTOU True True" in out, " | ".join(out)[-300:])
    finally:
        player.sd, devices.sd = real


def finish_checks() -> None:
    """Fim da musica: a nota aparece sempre, grave o servidor ou nao."""
    import tempfile
    qt_app()
    from PySide6.QtCore import QCoreApplication
    from bridges.app_bridge import AppBridge
    from bridges.audio_bridge import AudioBridge
    from bridges.perform_bridge import PerformBridge
    from engine import server_client as sc
    from engine.settings_store import SettingsStore
    print("\nfim da musica")

    def pump(s: float, until=None) -> bool:
        t = time.time()
        while time.time() - t < s:
            QCoreApplication.processEvents()
            time.sleep(0.005)
            if until and until():
                return True
        return False
    score = {"total": 77.0, "pitch": 80, "timing": 80, "stability": 80, "dynamics": 50, "coverage": 99, "version": 1, "bleed": 0.1}
    old = sc.CACHE
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        sc.CACHE = td / "notebook" / "cache"
        pkg = _mini_package(td / "pacotes" / "um", "Primeira")
        store = SettingsStore(td / "s.json")
        audio = AudioBridge(store, demo=True)
        perf = PerformBridge(audio, pkg)
        try:
            ab = AppBridge(audio, perf, store, db_path=td / "k.db", port=18779, offline=True)
            ab.lib.roots = [td / "pacotes"]
            ab.lib.scan()
            sid = ab.lib.songs()[0]["id"]
            nav: list[str] = []
            ab.navigate.connect(nav.append)

            def end(who: str) -> dict:
                nav.clear()
                perf.setSinger(who)
                perf._dir = pkg
                perf._result = dict(score)
                perf._set_state("finished")
                pump(0.3)
                return ab.resultInfo
            ab.lib.enqueue("Ana", sid)
            q = ab.lib.queue()[0]
            ab._current_item = ab.lib.start_singing(item_id=q["id"]) and q
            info = end("Ana")
            check("fim da musica grava a nota, mostra o lugar e libera a fila",
                  nav == ["result"] and info["saved"] and (info["rank"], info["rankOf"]) == (1, 1)
                  and ab.lib.party_queue()["now"] is None and ab.result["total"] == 77.0, str(info))
            real = ab.lib.db.save_performance
            ab.lib.db.save_performance = lambda *a, **k: (_ for _ in ()).throw(OSError("disco cheio"))
            ab._current_item = ab.lib.start_singing("Ana", sid)
            info = end("Ana")
            ab.lib.db.save_performance = real
            check("erro ao gravar aparece na tela, sem esconder a nota nem travar a fila",
                  nav == ["result"] and "disco cheio" in info["error"] and ab.lib.party_queue()["now"] is None, str(info))
            ab.shutdown()

            # musica que nem abriu: quem pediu continua na fila
            ab = AppBridge(audio, perf, store, db_path=td / "k.db", port=18779, offline=True)
            ab.lib.roots = [td / "pacotes"]
            for who in ("Ana", "Bia", "Caio"):
                ab.lib.enqueue(who, sid)
            (pkg / "notes.json").rename(pkg / "sumiu.json")
            ab._current_item = ab.lib.next_item()
            ab.lib.start_singing(item_id=ab._current_item["id"])
            perf.loadFrom(str(pkg))
            pump(5, lambda: perf.state == "error")
            check("musica que nao abre nao tira a pessoa da fila",
                  [q["singer"] for q in ab.lib.party_queue()["next"]] == ["Bia", "Ana", "Caio"], perf.error[:60])
            (pkg / "sumiu.json").rename(pkg / "notes.json")
            ab.shutdown()

            # modo servidor, com o servidor fora do ar desde o comeco
            song = {"artist": "Teste", "playable": 1, "has_lyrics": 0, "duration_s": 3, "difficulty": 1, "dir": "x"}
            item = {"requested_by": "convidado", "partner": None, "color": "#FF2D95", "partner_color": None, "state": "waiting", **song}
            sc._write_json(sc.CACHE / "catalogo.json", {
                "base": "http://127.0.0.1:18780", "session": {"id": 1, "token": "ABCDEF", "created_at": 0},
                "reads": {"songs": [{"id": 4, "title": "So na nuvem", **song}, {"id": 5, "title": "Primeira", **song}],
                          "queue": [{"id": 8, "position": 1, "song_id": 4, "singer": "Ana", "title": "So na nuvem", **item},
                                    {"id": 9, "position": 2, "song_id": 5, "singer": "Bia", "title": "Primeira", **item}],
                          "singers": [], "songs_with_runs": []}})
            pkg = _mini_package(sc.CACHE / "5", "Primeira")
            sc._write_json(pkg / ".stamps.json", {"notes.json": [(pkg / "notes.json").stat().st_size, 1]})
            ab = AppBridge(audio, perf, store, port=18781, offline=True, server="127.0.0.1:18780")
            ab.navigate.connect(nav.append)
            pump(6, lambda: ab.lib.online is False)
            check("sem servidor, a biblioteca diz quais musicas precisam de internet",
                  {s["title"]: s["needsNet"] for s in ab.songs} == {"So na nuvem": True, "Primeira": False})
            t0 = time.time()
            ab.startNext()
            took = time.time() - t0
            pump(5, lambda: perf.state in ("ready", "error"))
            check("sem servidor, o proximo da fila abre na hora, pulando a musica que nao esta aqui",
                  took < 0.3 and perf.state == "ready" and ab.nowSinging.get("singer") == "Bia",
                  f"{took:.2f} s, {ab.nowSinging.get('singer')}, {perf.state} {perf.error}")
            t0 = time.time()
            info = end("Bia")
            check("sem servidor, a nota aparece na hora e fica guardada para depois",
                  nav[-1] == "result" and info["pending"] and ab.server.pending_notes() == 1 and time.time() - t0 < 1
                  and ab.lib.party_queue()["done"][0]["singer"] == "Bia", str(info))
            ab.shutdown()
        finally:
            sc.CACHE = old
            perf.shutdown()


def qml_checks() -> None:
    """Carrega a interface inteira sem janela e falha em qualquer aviso de QML."""
    import subprocess
    print("\ninterface")
    # regra do projeto: nada de emoji nem simbolo de fonte como icone; so vetor
    # (components/Icon.qml no app, SVG embutido nas paginas). O sustenido das
    # notas (Do#) e escrita musical, nao icone.
    import re as _re
    emoji = _re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u2190-\u21FF"
                        "\u2300-\u23FF\u25A0-\u25FF\u266A\u266B]")
    here = Path(__file__).resolve().parent
    files = [*here.glob("qml/**/*.qml"), *here.glob("web/*.html"), here.parent / "Tutorial instalação fora da rede.html"]
    found = [f"{f.name}:{i}" for f in files if f.exists()
             for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if emoji.search(line.replace("\u266f", ""))]
    check("nenhum emoji como icone (so vetores)", not found, ", ".join(found[:6]))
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


def line_checks() -> None:
    """A letra na hora certa (festa de teste, 23/12/2026): a linha fica ate ser cantada
    inteira, e a primeira aparece desde o comeco da introducao."""
    import tempfile
    from bridges.perform_bridge import display_lines, enter_times
    print("\nletra na hora certa")

    def line(*words) -> dict:
        ws = [{"w": w, "t": t, "e": e} for w, t, e in words]
        return {"start": ws[0]["t"], "end": ws[-1]["e"], "words": ws}
    a = line(("um", 10.0, 10.5), ("dois", 11.5, 12.0))
    got = [round(enter_times([a, b])[1], 2) for b in (
        line(("tres", 15.0, 15.5)),        # com folga: 0,6 s antes de ser cantada
        line(("tres", 12.1, 12.5)),        # colada: quando "dois" esta acabando
        line(("tres", 11.2, 11.9)))]       # cantadas juntas: quando a segunda comeca
    check("a linha so troca depois de cantada inteira, e nunca atrasa a proxima", got == [14.4, 11.85, 11.2], str(got))
    got = enter_times([line(("um", 10.0, 10.5), ("ah", 11.0, 40.0)), line(("tres", 40.0, 41.0))])[1]
    check("palavra com o fim mal medido nao segura a linha", round(got, 2) == 39.4, str(got))
    rng = np.random.default_rng(3)
    ls = []
    for s in np.sort(rng.uniform(0, 200, 90)):         # linhas de qualquer jeito, inclusive umas sobre as outras
        t = s + np.sort(rng.uniform(0, 4, 5))
        ls.append(line(*[("x", float(u), float(u + d)) for u, d in zip(t, rng.uniform(0.05, 2, 5))]))
    ls = display_lines(ls)
    e = enter_times(ls)
    check("com linhas uma sobre a outra a ordem nao volta, e nenhuma entra depois de comecar a ser cantada",
          e == sorted(e) and all(l["start"] - 0.6 - 1e-9 <= x <= l["start"] for x, l in zip(e, ls)), f"{len(ls)} linhas")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        for name in ("com", "sem"):                     # voz so a partir dos 8 s
            d = _mini_package(td / name, name, 16.0)
            ref = dict(np.load(d / "reference.npz"))
            ref["midi"][:800], ref["rms"][:800] = np.nan, 0.0
            np.savez(d / "reference.npz", **ref)
            (d / "notes.json").write_text(json.dumps([{"start": 8.0, "end": 16.0, "midi": 57.0}]), encoding="utf-8")
        (td / "com" / "lyrics.json").write_text(json.dumps({"lines": [
            line(("primeira", 8.0, 8.6), ("linha", 8.8, 9.2), ("inteira", 9.6, 10.0)),
            line(("segunda", 10.1, 10.8), ("linha", 11.0, 11.6))], "pad": "x" * 5000}), encoding="utf-8")
        got = _open_app(td, f"""
import json
def until(f, s=10.0):
    t = time.time()
    while time.time() - t < s and not f(): QCoreApplication.processEvents(); time.sleep(0.003)
panel, first, lyric = find("introPanel"), find("introLine"), find("lyric")
def at(s):
    perf._player.heard_time = lambda: s
    perf.tick(); spin(0.4)
    shown = val(lyric, "shown")
    return [panel.isVisible(), first.isVisible() and first.property("text"), lyric.isVisible(),
            " ".join(w["w"] for w in shown["words"]) if shown else "", round(lyric.property("countdown"), 1)]
out = {{}}
for name in ("com", "sem"):
    perf.loadFrom({str(td)!r} + "/" + name); screen("perform"); until(lambda: perf.state in ("ready", "error"))
    perf.play(); spin(0.05); perf.togglePause()
    out[name] = [at(s) for s in ((0.5, 3.9, 4.6, 9.7, 10.2) if name == "com" else (0.5, 7.6, 7.8))]
    if name == "com":
        perf.nudgeLyrics(-3000); out["curta"] = at(0.5); perf.nudgeLyrics(3000)
print("LETRA", json.dumps(out))
""")
    r = next((json.loads(ln.split(" ", 1)[1]) for ln in got if ln.startswith("LETRA ")), {})
    one, two = "primeira linha inteira", "segunda linha"
    c = r.get("com") or [[]] * 5
    check("primeira linha a mostra desde o comeco do prepare-se", c[0] == c[1] == [True, one, False, "", 0], str(c[:2] if c[0] else got[-3:]))
    check("a letra assume 4 s antes da voz, com a contagem dela", c[2] == [False, False, True, one, 3.4], str(c[2]))
    check("a linha fica ate a ultima palavra ser cantada", c[3][3:4] == [one] and c[4][3:4] == [two], str(c[3:]))
    check("introducao curta: a letra aparece direto", (r.get("curta") or [None] * 3)[::2][:2] == [False, True], str(r.get("curta")))
    check("musica sem letra: o prepare-se vai ate a voz, sem linha", [x[:2] for x in r.get("sem", [])] == [[True, False], [True, False], [False, False]], str(r.get("sem")))


def voice_checks() -> None:
    """Retorno do microfone, eco, afinador e niveis de dificuldade (11/12/2026)."""
    print("\n== voz no fone e dificuldade ==")
    import time as _t
    from engine.voicefx import VoiceFX, VoiceParams
    sr, hop = 48000, 480
    t = np.arange(sr * 2) / sr
    f_in = 440.0 * 2 ** (0.4 / 12)                       # 40 cents acima do La
    x = (0.3 * np.sin(2 * np.pi * f_in * t)).astype(np.float32)
    fx = VoiceFX(VoiceParams(monitor=True, volume=1.0, echo=0.0, tune=1.0, boost=False), sr, hop)
    fx.midi = 69.4
    t0 = _t.perf_counter()
    out = np.concatenate([fx.process(x[i:i + hop]) for i in range(0, len(x), hop)])
    per_block_ms = (_t.perf_counter() - t0) * 1000 / (len(x) // hop)
    seg = out[sr // 2:]                                  # passagens por zero: frequencia media
    z = np.where(np.diff(np.signbit(seg)))[0]
    f_out = (len(z) - 1) / 2 / ((z[-1] - z[0]) / sr)
    cents = 1200 * np.log2(f_out / 440.0)
    check("afinador leva a voz para o semitom mais proximo", abs(cents) < 10,
          f"entrada +40 cents -> saida {cents:+.1f} cents")
    check("efeitos cabem no tempo do audio", per_block_ms < 2.0, f"{per_block_ms:.2f} ms por bloco de 10 ms")
    fx2 = VoiceFX(VoiceParams(monitor=True, volume=1.0, echo=0.6, tune=0.0, boost=False), sr, hop)
    burst = np.zeros(sr, np.float32); burst[:hop] = 0.5
    y = np.concatenate([fx2.process(burst[i:i + hop]) for i in range(0, sr, hop)])
    tail = float(np.sqrt(np.mean(y[int(0.2 * sr):int(0.5 * sr)] ** 2)))
    check("eco deixa cauda depois da voz parar", tail > 1e-3, f"rms da cauda {tail:.4f}")
    fx3 = VoiceFX(VoiceParams(monitor=True, volume=1.0, echo=0.0, tune=0.0, boost=False), sr, hop)
    check("sem eco e sem afinador o retorno e a voz como entrou",
          np.allclose(fx3.process(x[:hop]), x[:hop], atol=1e-6))
    # microfone baixo (medido no mic USB do usuario: voz ~-40 dB) e silencio com chiado
    fx4 = VoiceFX(VoiceParams(monitor=True, volume=1.0, echo=0.0, tune=0.0, boost=True), sr, hop)
    quiet = (0.014 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    hiss = (np.random.default_rng(1).normal(0, 0.0003, sr)).astype(np.float32)
    z = np.concatenate([quiet, hiss])
    y4 = np.concatenate([fx4.process(z[i:i + hop]) for i in range(0, len(z), hop)])
    db = lambda a: 20 * np.log10(np.sqrt(np.mean(a ** 2)) + 1e-12)
    check("reforco leva a voz baixa ao nivel da musica", -22 < db(y4[sr:2 * sr]) < -14,
          f"voz {db(quiet):.0f} dB -> {db(y4[sr:2 * sr]):.0f} dB")
    check("reforco nao transforma silencio em chiado", db(y4[2 * sr + sr // 2:]) < -60,
          f"chiado {db(hiss):.0f} dB -> {db(y4[2 * sr + sr // 2:]):.0f} dB")

    from scoring import PitchTrack, config_for, score_performance, segment_notes
    rng = np.random.default_rng(3)
    ref_m = np.full(1200, np.nan)
    for k in range(10):
        ref_m[k * 120: k * 120 + 90] = 60 + (k % 5)
    ref = PitchTrack(0.01, ref_m, np.where(np.isnan(ref_m), 0.0, 0.1))
    sung = ref_m + rng.normal(0.9, 0.5, len(ref_m))          # quase um semitom fora
    sung[rng.random(len(sung)) < 0.15] = np.nan
    user = PitchTrack(0.01, sung, np.where(np.isnan(sung), 0.0, 0.1))
    tot = {}
    for lvl in ("muito_dificil", "dificil", "medio", "facil", "muito_facil"):
        cfg = config_for(lvl)
        tot[lvl] = score_performance(segment_notes(ref, cfg), ref, user, cfg).total
    vals = list(tot.values())
    check("mesmo canto pontua mais nos niveis mais faceis", all(a < b for a, b in zip(vals, vals[1:])),
          " < ".join(f"{k} {v:.0f}" for k, v in tot.items()))
    check("muito dificil e a regua original",
          score_performance(segment_notes(ref), ref, user).total == tot["muito_dificil"])
    # nota cantada uma oitava fora no meio da musica: so os niveis faceis perdoam
    _oct = ref_m.copy()
    _oct[len(_oct) // 2:] += 12.0
    _uo = PitchTrack(0.01, _oct, np.where(np.isnan(_oct), 0.0, 0.1))
    _hard = score_performance(segment_notes(ref), ref, _uo).total
    _easy = score_performance(segment_notes(ref, config_for("facil")), ref, _uo, config_for("facil")).total
    check("niveis faceis aceitam trecho uma oitava acima", _easy >= 95 and _hard < 80, f"facil {_easy:.0f}, muito dificil {_hard:.0f}")

    import tempfile
    with tempfile.TemporaryDirectory() as td:
        from engine.library import Library
        lib = Library(Path(td) / "k.db")
        sid = lib.db.run("INSERT INTO songs(title, artist, created_at, updated_at) VALUES('T','A',?,?)",
                         _t.time(), _t.time()).lastrowid
        lib.save_performance(sid, "Ana", {"total": 80.0, "bleed": 0.1, "version": 1, "difficulty": "facil"})
        lib.save_performance(sid, "Bia", {"total": 70.0, "bleed": 0.1, "version": 1})
        rk = {r["name"]: r["difficulty"] for r in lib.ranking()}
        check("nivel gravado na nota e mostrado no ranking", rk == {"Ana": "facil", "Bia": "muito_dificil"}, f"{rk}")
        n = lib.reset_ranking()
        left = lib.db.one("SELECT COUNT(*) c FROM performances")["c"]
        check("zerar ranking esvazia o ranking e guarda as notas", n == 2 and lib.ranking() == [] and left == 2,
              f"{n} notas tiradas, {left} no banco")
        lib.db.conn.close()


def display_checks() -> None:
    """Linha da voz na tela, referencia sem instrumento vazado e PIN do ranking."""
    print("\n== tela, referencia e PIN do ranking ==")
    import math as _m
    from engine.smooth import PitchSmoother
    rng = np.random.default_rng(5)
    raw = 60 + rng.normal(0, 0.35, 300)                  # voz parada, detector tremendo
    raw[rng.random(300) < 0.05] = np.nan                 # falhas de um quadro
    raw[50] = 72.0; raw[120] = 48.0                       # pulos de oitava isolados
    raw[200:] += 4                                        # troca real de nota
    sm = PitchSmoother()
    out = np.array([sm.feed(float(v)) for v in raw])
    seg = out[20:190]
    check("linha na tela tremendo bem menos que o detector",
          np.nanstd(seg) < 0.5 * np.nanstd(raw[20:190][np.abs(raw[20:190] - 60) < 3]),
          f"desvio {np.nanstd(raw[20:190][np.abs(raw[20:190] - 60) < 3]):.2f} -> {np.nanstd(seg):.2f} semitons")
    check("pulo de oitava isolado nao aparece", np.nanmax(np.abs(seg - 60)) < 1.5)
    check("troca real de nota aparece em ate 50 ms", abs(out[205] - 64) < 0.6, f"{out[205]:.2f}")
    raw = np.full(400, 60.0)
    for i in (50, 90, 130):
        raw[i:i + 3] = 65.0                               # 30 ms fora: consoante, respiro
    raw[200:] = 67.0
    sm = PitchSmoother()
    out = np.array([sm.feed(float(v)) for v in raw])
    mid = np.sum((out > 60.5) & (out < 66.5))
    check("salto de 30 ms nao aparece, e o de verdade vai direto, sem riscar o caminho",
          np.nanmax(np.abs(out[:200] - 60)) < 0.5 and mid == 0 and abs(out[206] - 67) < 0.1, f"{mid} quadros no meio do caminho, {out[206]:.1f}")

    # a sessao, quadro a quadro, sem placa de som
    from types import SimpleNamespace
    from engine.session import PerformSession
    from scoring import DIFFICULTIES, Note, PitchTrack, config_for, score_performance

    def session(notes, ref, level):
        pkg = SimpleNamespace(notes=notes, reference=ref, playback_midi=None)
        return PerformSession(pkg, SimpleNamespace(samplerate=44100, hop=441), 0.0, None, save=False, source=queue.Queue(), difficulty=level)

    def feed(s, midi):
        for i, m in enumerate(midi):
            s._frame(i * 0.01, 0.0 if np.isnan(m) else 440.0 * 2 ** ((m - 69) / 12), 1.0)
            yield s

    # meia oitava longe da nota, a linha trocava de oitava a cada tremida
    long = [Note(0.0, 10.0, 60.0)]
    s = session(long, PitchTrack(0.01, np.full(1000, 60.0), np.full(1000, 0.1)), "facil")
    sung = np.where(np.arange(1000) < 500, 66.0 + rng.normal(0, 0.5, 1000), 60.0)
    line, cut = [], 0
    for x in feed(s, sung):
        line.append(x._disp)
        if len(line) > 100:                               # os primeiros quadros sao do filtro enchendo
            cut = max(cut, sum(_m.isnan(v) for _, v in x._trail))
    jumps = int(np.sum(np.abs(np.diff(np.array(line)[5:])) > 4))
    check("cantar a meia oitava da nota nao faz a linha pular", jumps <= 1, f"{jumps} pulo(s) em 10 s")
    check("no salto a linha corta em vez de riscar a tela de cima a baixo", cut == 1, f"{cut} corte(s)")

    # festa: desafina, entra tarde, pula nota. O numero da tela tem de prometer a nota do fim
    notes, ref, t = [], [], 1.0
    for _ in range(120):
        d = float(rng.uniform(0.25, 0.7))
        notes.append(Note(t, t + d, float(rng.integers(55, 70))))
        t += d + float(rng.choice([0.02, 0.25, 0.6]))
    grid = np.arange(int((t + 1) * 100)) * 0.01
    ref, voice = np.full(len(grid), np.nan), np.full(len(grid), np.nan)
    for nt in notes:
        ref[(grid >= nt.start) & (grid < nt.end)] = nt.midi
        if rng.random() > 0.15:
            on = nt.start + float(rng.normal(0.06, 0.12))
            sing = (grid >= on) & (grid < nt.end - 0.02)
            voice[sing] = nt.midi + float(rng.normal(0, 1.5)) + rng.normal(0, 0.4, sing.sum())
    track = PitchTrack(0.01, ref, np.where(np.isnan(ref), 0.0, 0.1))
    user = PitchTrack(0.01, voice, np.where(np.isnan(voice), 0.0, 0.05))
    far = {}
    for lv in DIFFICULTIES:
        s = session(notes, track, lv)
        half = [x._live for x in feed(s, voice)][len(grid) // 2]
        s._thread = SimpleNamespace(join=lambda timeout=None: None)
        s.drain()
        far[lv] = (round(half), round(s._live), round(score_performance(notes, track, user, config_for(lv)).total))
    check("numero durante a musica perto da nota do fim, em todos os niveis",
          all(abs(live - end) <= 5 and abs(half - end) <= 10 for half, live, end in far.values()), f"metade, fim da musica, nota: {far}")

    from scoring import PitchTrack, drop_weak_voice
    midi = np.full(1000, 62.0)
    rms = np.full(1000, 0.1)
    rms[600:800] = 0.0005                                 # voz 46 dB abaixo: instrumento vazado
    clean = drop_weak_voice(PitchTrack(0.01, midi, rms))
    from scoring import segment_notes
    nn = segment_notes(clean)
    check("notas em numero comum (a tela nao desenha np.float64)",
          nn and all(type(v) is float for n in nn for v in (n.start, n.end, n.midi)),
          f"{len(nn)} notas")
    check("trecho com a voz quase muda sai da referencia",
          np.isnan(clean.midi[600:800]).all() and not np.isnan(clean.midi[:600]).any())

    import engine.pin as pinmod
    from engine.pin import PinGuard
    saved_default = pinmod.DEFAULT_FILE
    pinmod.DEFAULT_FILE = Path("nao-existe-pin.json")      # sem o PIN desta maquina
    class _S:
        d = {}
        def last(self, k, dflt=None): return self.d.get(k, dflt)
        def set_last(self, **kv): self.d.update(kv)
    g = PinGuard(_S())
    g.change("", "5555")
    check("zerar ranking recusa PIN errado", g.check("1234")[0] is False and g.check("5555")[0] is True)
    pinmod.DEFAULT_FILE = saved_default

    # modo servidor: a pagina do celular chama a biblioteca com argumentos com
    # nome (requested_by, partner, limit); eles precisam chegar ao servidor
    from engine.server_client import RemoteLibrary
    class _H:
        base = "http://teste"
        sent: list = []
        def post(self, path, body, timeout=60):
            self.sent.append(body); return {"result": {"position": 1} if body["method"] == "enqueue" else []}
        def get(self, *a, **k): return {}
    h = _H(); rl = RemoteLibrary(h)
    rl.enqueue("Duda", 3, requested_by="convidado", partner="Eva")
    rl.ranking(session_only=True, limit=30)
    check("modo servidor repassa argumentos com nome (fila e ranking do celular)",
          h.sent[0].get("kwargs") == {"requested_by": "convidado", "partner": "Eva"}
          and h.sent[1]["args"] == [None, True, 30], str(h.sent))
    rl.rename_song(3, "Novo", "Art")
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "karaoke-server"))
    import api as _api
    check("renomear passa pelo servidor (liberado no RPC)",
          h.sent[2]["method"] == "rename_song" and h.sent[2]["args"] == [3, "Novo", "Art"]
          and "rename_song" in _api.RPC, str(h.sent[2]))


def lyric_checks() -> None:
    """Letra completa (11/12/2026): o que aparece na tela e o que falta."""
    print("\n== letra completa ==")
    # escolha da letra no LRCLIB, sem rede: so aceita titulo que bate e duracao parecida
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "karaoke-slice"))
    import lyrics as _ly
    _orig = _ly._http_json
    _fake = [{"id": 1, "artistName": "MC Fulano", "trackName": "Tom de Pele", "duration": 180.0, "syncedLyrics": "[00:01.00] x"},
             {"id": 2, "artistName": "Veigh", "trackName": "Novo Balanço", "duration": 140.0, "syncedLyrics": "[00:01.00] y"},
             {"id": 3, "artistName": "Joao Gomes", "trackName": "Dengo (Ao Vivo)", "duration": 200.0, "syncedLyrics": "[00:01.00] z"}]
    _ly._http_json = lambda url: _fake
    try:
        check("letra de outra musica com nome parecido e recusada",
              _ly.search_lrclib(None, None, _ly.guess_query("Teste Remoto - Tom de Teste.wav"), 25.0, False) is None)
        h = _ly.search_lrclib(None, None, _ly.guess_query("1. VEIGH - NOVO BALANÇO (Dos Prédios Deluxe).mp3"), 141.0, False)
        check("letra certa continua aceita", h and h["id"] == 2)
        h = _ly.search_lrclib(None, None, _ly.guess_query("Joao Gomes - Dengo (Ao Vivo).mp3"), 330.0, True)
        check("titulo certo com duracao muito diferente e recusado", h is None)
    finally:
        _ly._http_json = _orig
    import urllib.parse
    # 14/12/2026: nome sujo de video, varias combinacoes e conferencia pela voz
    check("nome de video limpo vira artista e titulo",
          ("Marina Sena", "Lua Cheia") in _ly.name_pairs("Marina Sena - Topic", "Marina Sena - Lua Cheia (Visualizer)", "x.mp3")
          and ("Tribalistas", "Já Sei Namorar") in _ly.name_pairs(None, None, "Tribalistas - Já Sei Namorar (Clipe Oficial).mp3"),
          str(_ly.name_pairs("Marina Sena - Topic", "Marina Sena - Lua Cheia (Visualizer)", "x.mp3")))
    _rom = "[00:01.00] E como eu nao sei rezar so queria mostrar meu olhar meu olhar meu olhar\n[00:05.00] Sou caipira Pirapora Nossa Senhora de Aparecida ilumina a mina escura e funda o trem da minha vida"
    _other = "[00:01.00] Pare de falar do meu jeito de viver que agora eu vou dancar a noite inteira com voce"
    def _fake2(url):
        q = urllib.parse.parse_qs(url.split("?", 1)[1])
        if "artist_name" in q:
            return [{"id": 10, "artistName": "Lua Nova", "trackName": "Lua Cheia", "duration": 200.0, "syncedLyrics": _other}] \
                if q["artist_name"][0] == "Lua Nova" else []
        if q.get("track_name") == ["Romaria"]:
            return [{"id": 11, "artistName": "Renato Teixeira", "trackName": "Romaria", "duration": 245.0, "syncedLyrics": _rom},
                    {"id": 12, "artistName": "Outro Grupo", "trackName": "Romaria", "duration": 230.0, "syncedLyrics": _other}]
        return []
    _ly._http_json = _fake2
    _calls = []
    try:
        h, how = _ly.find_lyrics("Lua Nova", "Lua Nova - Lua Cheia (Clipe Oficial)", "", 200.0, False,
                                 heard=lambda: _calls.append(1) or "")
        check("letra com artista e titulo batendo entra sem conferir a voz", h and h["id"] == 10 and not _calls and how["by"] == "nome", str(how))
        _voz = "como eu nao sei rezar so queria mostrar meu olhar sou caipira pirapora nossa senhora aparecida ilumina mina escura funda trem vida"
        h, how = _ly.find_lyrics(None, None, "Jair Rodrigues - Romaria.mp3", 242.0, False, heard=lambda: _voz)
        check("outra gravacao da mesma musica entra se bater com a voz", h and h["id"] == 11 and how["by"] == "voz", str(how))
        h, how = _ly.find_lyrics(None, None, "Jair Rodrigues - Romaria.mp3", 242.0, False,
                                 heard=lambda: "baby baby oh yeah tonight dancing forever")
        check("titulo igual com letra que nao bate com a voz e recusado", h is None and how["by"] == "recusada pela voz", str(how))
        def _boom(): raise RuntimeError("sem placa")
        h, how = _ly.find_lyrics(None, None, "Jair Rodrigues - Romaria.mp3", 242.0, False, heard=_boom)
        check("sem como conferir a voz nao arrisca letra de outro artista", h is None, str(how))
        # lista de versoes para a pessoa escolher no editor "Letra"
        vs = _ly.lyrics_versions(None, None, "Jair Rodrigues - Romaria.mp3", 242.0, heard=lambda: _voz, current_id=12)
        check("lista de versoes traz a em uso primeiro e diz quanto cada uma bate com a voz",
              [v["id"] for v in vs] == [12, 11] and vs[0]["current"] and vs[1]["heard"] > 0.5 > vs[0]["heard"]
              and vs[1]["preview"] and vs[1]["synced"], str([(v["id"], v["heard"], v["current"]) for v in vs]))
        vs = _ly.lyrics_versions(None, None, "Jair Rodrigues - Romaria.mp3", 242.0, heard=_boom)
        check("lista de versoes sem transcricao ainda mostra as versoes", len(vs) == 2 and all(v["heard"] is None for v in vs))
    finally:
        _ly._http_json = _orig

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

    # ---- silabas (botao "Silabas"): divisao, tempos e passagem para a tela
    import syllables as _syl
    pt = {w: "-".join(_syl.split(w, "pt")) for w in
          ["coração", "água", "aquele", "guerra", "poeira", "sonho", "romaria", "pai", "dia", "caminhão", "transporte", "pó,"]}
    check("silabas em portugues", list(pt.values()) == ["co-ra-ção", "á-gua", "a-que-le", "guer-ra", "po-ei-ra", "so-nho",
                                                      "ro-ma-ri-a", "pai", "di-a", "ca-mi-nhão", "trans-por-te", "pó,"],
          " ".join(pt.values()))
    en = {w: "-".join(_syl.split(w, "en")) for w in ["darkness,", "love", "table", "little", "crying", "beautiful", "smile", "wanted"]}
    check("silabas em ingles (aproximado: e mudo, consoante + le, y)",
          list(en.values()) == ["dark-ness,", "love", "ta-ble", "lit-tle", "cry-ing", "beau-ti-ful", "smile", "wan-ted"],
          " ".join(en.values()))
    check("silabas nunca perdem caractere da tela",
          all("".join(_syl.split(x, lg)) == x for lg in ("pt", "en") for x in ["(and", "I'll", "coração,", "x", "", "123"]))
    alpha = set("abcdefghijklmnopqrstuvwxyz'")
    st, measured = _ly._syllable_times(["dark", "ness,"], 14.25, 16.25,
                                      [(14.25 + i * 0.1, 14.35 + i * 0.1) for i in range(4)] +
                                      [(14.65 + i * 0.4, 15.05 + i * 0.4) for i in range(4)], alpha)
    check("silaba usa o tempo medido das letras (nota segurada fica longa)",
          measured and abs(st[1] - 14.65) < 0.05, str([round(x, 2) for x in st]))
    st, measured = _ly._syllable_times(["dark", "ness"], 14.25, 16.25, [(40.0, 40.1)] * 8, alpha)
    check("sem medida que caia na palavra reparte pelas letras", not measured and abs(st[1] - 15.25) < 0.01)
    midi = np.full(300, np.nan); midi[50:150] = 60.0; midi[150:250] = 64.0
    ons = _ly.note_onsets(midi, 0.01)
    check("comecos de nota: entrada da voz e troca de altura", any(abs(o - 0.5) < 0.02 for o in ons)
          and any(abs(o - 1.5) < 0.03 for o in ons), str([round(o, 2) for o in ons]))
    d = display_lines([{"start": 1.0, "end": 3.0, "ok": True,
                        "words": [{"t": 1.0, "e": 3.0, "w": "darkness", "sy": [[4, 0.9, 1.4], [4, 1.4, 3.0]]},
                                  {"t": 3.0, "e": 3.2, "w": "oh"}]}])
    check("tela recebe as silabas, sem comecar antes da palavra",
          d[0]["words"][0]["sy"] == [[4, 1.0, 1.4], [4, 1.4, 3.0]] and "sy" not in d[0]["words"][1])

    # legenda silaba por silaba em toda musica (shared/syllables.line_pieces)
    from bridges.perform_bridge import add_pieces
    hop = 0.01
    midi = np.full(600, np.nan)
    midi[100:130] = 60.0          # "co" curto
    midi[130:300] = 62.0          # "ra" segurado 1,7 s ...
    midi[200:300] = 65.0          # ... com troca de nota no meio (melisma)
    midi[340:380] = 60.0          # depois de 0,4 s sem voz: "ção"? nao, outra palavra
    ws = [{"t": 1.0, "e": 3.0, "w": "cora"}, {"t": 3.4, "e": 3.8, "w": "sol"}]
    lp = add_pieces([{"start": 1.0, "end": 3.8, "ok": True, "words": ws}], midi, hop)[0]["pieces"]
    check("toda musica vira silabas (sem botao): co-ra + sol",
          [p["s"] for p in lp] == ["co", "ra", "sol"] and [p["end"] for p in lp] == [False, True, True],
          str([(p["s"], p["t"], p["e"]) for p in lp]))
    check("silaba encaixa no comeco da nota", abs(lp[1]["t"] - 1.3) < 0.03, str(lp[1]["t"]))
    check("nota segurada ganha traco e melisma marca a troca de nota",
          lp[1]["hold"] >= 1.5 and len(lp[1]["marks"]) == 1 and 0.4 < lp[1]["marks"][0] < 0.5 and lp[0]["hold"] < 0.6,
          str(lp[1]))
    check("respiro marcado onde a voz para entre palavras", lp[1]["breath"] and not lp[2]["breath"])
    lp = add_pieces([{"start": 1.0, "end": 3.0, "ok": True,
                      "words": [{"t": 1.0, "e": 3.0, "w": "cora", "sy": [[2, 1.0, 1.2], [2, 1.2, 3.0]]}]}])[0]["pieces"]
    check("silabas medidas pelo botao valem na tela; sem voz original nao ha traco",
          [(p["s"], p["t"]) for p in lp] == [("co", 1.0), ("ra", 1.2)] and all(p["hold"] == 0 for p in lp))

    # "Silabas em todas": varios pedidos, um processo por vez na placa de video
    import time as _time
    from engine import preparer as _pm
    _live, _peak, _cmds = [0], [0], []
    class _FakeProc:
        def __init__(self, cmd, **kw):
            _cmds.append(cmd); _live[0] += 1; _peak[0] = max(_peak[0], _live[0])
            self.stdout = iter(["silabas: pronto\n"])
        def wait(self):
            _time.sleep(0.15); _live[0] -= 1; return 0
    _orig_popen = _pm.subprocess.Popen
    _pm.subprocess.Popen = _FakeProc
    try:
        pq = _pm.Preparer(on_change=lambda: None)
        for i in range(4):
            pq.redo_lyrics(Path(f"pacote{i}"), f"letra:{i}", None, None, True)
        states = [pq.jobs[f"letra:{i}"]["state"] for i in range(4)]
        t0 = _time.time()
        while any(pq.jobs[f"letra:{i}"]["state"] != "done" for i in range(4)) and _time.time() - t0 < 10:
            _time.sleep(0.05)
        check("silabas em todas: fila de um por vez, todas terminam",
              _peak[0] == 1 and all(pq.jobs[f"letra:{i}"]["state"] == "done" for i in range(4))
              and all("--syllables" in c for c in _cmds) and "pending" in states,
              f"pico {_peak[0]}, estados no inicio {states}")
    finally:
        _pm.subprocess.Popen = _orig_popen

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


def analyzer_checks() -> None:
    """Teste de microfone: altura, ruido e nota sustentada."""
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


# Cada parte e independente (pasta temporaria e porta proprias), das mais
# demoradas para as mais rapidas. Em sequencia levavam 4 minutos (22/12/2026).
def feedback_checks() -> None:
    """Aba Feedback do celular: qualquer pessoa escreve, so o PIN abre a lista."""
    import tempfile
    import urllib.error
    import urllib.request
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "karaoke-server"))
    import api
    from bridges.app_bridge import _Remote
    from engine import guest_server as gsm
    from engine import server_client as sc
    from engine.library import MAX_FEEDBACK, Library
    from engine.photos import PhotoStore
    print("\nfeedback pelo celular")

    class Pin:                                  # o PIN de verdade tem a parte "pin"
        def check(self, pin, who=""): return (pin == "2468", "" if pin == "2468" else "PIN errado")
    class App: ...

    def call(path: str, body: dict) -> tuple[int, dict | str]:
        req = urllib.request.Request("http://127.0.0.1:18791" + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            return 200, json.loads(urllib.request.urlopen(req, timeout=5).read())
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        lib = Library(td / "k.db", roots=[])
        lib.singer_id("Ana")
        lib.db.run("DROP TABLE feedback")
        lib.db.conn.close()
        lib = Library(td / "k.db", roots=[])
        check("banco de antes desta versao ganha a tabela e guarda o que tinha",
              lib.feedbacks() == [] and [s["name"] for s in lib.singers()] == ["Ana"])

        app = App()
        app.pin, app.lib = Pin(), lib
        gs = gsm.GuestServer(lib, port=18791, photos=PhotoStore(td / "fotos"))
        gs.remote = _Remote(app)
        gs.start()
        tok = lib.session["token"]
        def send(text: str, uid: str = "", name: str = "", kind: str = "comentario", s: str = tok) -> int:
            return call("/api/feedback", {"s": s, "id": uid, "kind": kind, "text": text, "name": name})[0]
        codes = [send("oi", s="ERRADO"), send(" \n "), send("x" * (MAX_FEEDBACK + 1)),
                 call("/api/feedback/list", {"s": "ERRADO", "pin": "2468"})[0]]
        check("codigo errado, mensagem vazia ou comprida demais: nada entra", codes == [403, 400, 400, 403] and not lib.feedbacks(), str(codes))
        for _ in range(2):                      # a resposta se perdeu e o celular mandou a mesma de novo
            send("A letra travou\nna segunda", "a1", "Bia", "erro")
        send("Adorei", "a2", kind="tipo inventado")
        code, r = call("/api/feedback/list", {"s": tok, "pin": "2468"})
        got = [(x["kind"], x["name"], x["text"], x["thisParty"]) for x in r["rows"]] if code == 200 else r
        check("com o PIN a lista abre, a mais nova primeiro, sem repetir a reenviada; nome e opcional",
              got == [("comentario", "", "Adorei", True), ("erro", "Bia", "A letra travou\nna segunda", True)], str(got))
        t = call("/api/remote/unlock", {"s": tok, "pin": "2468"})[1]["t"]
        no = [call("/api/feedback/list", {"s": tok, **x}) for x in ({"pin": "1111"}, {}, {"t": t})]
        check("sem o PIN a lista nao sai, nem com o Controle liberado neste celular",
              all(c == 403 and "travou" not in str(b) for c, b in no), str(no))
        dump = "\n".join(lib.db.conn.iterdump())
        check("escrever nao cria cantor, e o banco nao guarda de qual celular veio",
              [s["name"] for s in lib.singers()] == ["Ana"] and "127.0.0.1" not in dump and "Adorei" in dump)
        for i in range(3):
            send(f"mensagem {i}", f"b{i}")
        over, again = send("sexta", "b9"), send("mensagem 2", "b2")
        for seen in gs._feedback_at.values():
            for k in seen:
                seen[k] -= gsm.FEEDBACK_EVERY_S + 1
        check("no maximo 5 por celular a cada 10 min; reenviar a mesma pode, e depois libera",
              [over, again, send("depois", "c1")] == [429, 200, 200] and len(lib.feedbacks()) == 6, f"{over} {again}")
        time.sleep(0.05)
        lib.new_session()
        check("festa nova: as mensagens antigas continuam, separadas", [x["this_party"] for x in lib.feedbacks()] == [0] * 6)
        gs.stop()

        # ---- modo servidor
        old_cache, sc.CACHE = sc.CACHE, td / "notebook" / "cache"
        srv = api.Server(db=td / "casa.db")
        web_api = _Api(lambda: api.build_app(srv), 18792)
        web_api.up()
        try:
            c = sc.ServerClient("http://127.0.0.1:18792")
            c.poll()
            v = srv.version
            c.lib.save_feedback({"kind": "erro", "text": "primeira", "name": "Ana", "uid": "s1"})
            check("com servidor, a mensagem fica no desktop e as telas nao recarregam por ela",
                  [x["text"] for x in c.lib.feedbacks()] == ["primeira"] and srv.version == v)
            now, api.RPC, msgs = api.RPC, api.RPC - {"save_feedback", "feedbacks"}, []
            for fn in (lambda: c.lib.save_feedback({"text": "segunda", "uid": "s2"}), c.lib.feedbacks):
                try:
                    fn(); msgs.append("")
                except ValueError as e:
                    msgs.append(str(e))
            api.RPC = now
            check("servidor ainda na versao anterior: diz o que fazer, nao finge que guardou",
                  all("desligar e ligar" in m for m in msgs) and not len(c.lib.outbox), str(msgs))
            web_api.down()
            c.poll()
            waiting = c.lib.save_feedback({"text": "sem internet", "uid": "s3"})
            try:
                c.lib.feedbacks(); off = False
            except sc.OfflineError:
                off = True
            time.sleep(0.4)
            srv.lib.new_session()               # outra festa comeca antes de a mensagem chegar
            time.sleep(0.8)
            web_api.up()
            sc.ServerClient("http://127.0.0.1:18792").poll()        # app fechado e aberto de novo
            row = srv.lib.feedbacks()[0]
            check("sem internet a mensagem espera em disco e chega com a hora e a festa certas",
                  waiting == 0 and off and row["text"] == "sem internet" and time.time() - row["created_at"] > 1.0
                  and not row["this_party"], str(row))
            disk = "".join(p.read_text(encoding="utf-8") for p in (td / "notebook").rglob("*.json"))
            check("a lista nunca fica guardada no notebook, onde abriria sem o PIN", "catalogo" in str(list((td / "notebook").rglob("*.json")))
                  and "primeira" not in disk)
        finally:
            web_api.down()
            sc.CACHE = old_cache


def order_checks() -> None:
    """Ordem das musicas: artista, titulo ou recentes, na TV e no celular."""
    import tempfile
    import urllib.request
    from engine.guest_server import GuestServer
    from engine.library import Library, sort_songs
    print("\nordem das musicas")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        td = Path(td)
        lib = Library(td / "k.db", roots=[])
        far = time.time() + 1e6     # datas no futuro: a musica de preparado/, que o app acha ao abrir, nunca e a mais nova
        def add(title: str, artist: str | None, at: float) -> None:
            sid = lib.db.upsert_song(title=title, artist=artist, content_hash=title)[0]
            lib.db.mark_song(sid, playable=1)
            lib.db.run("UPDATE songs SET created_at=? WHERE id=?", far + at, sid)
        mine = {"Zebra": "Ágata", "abelha": "banda", "Água": "Zeca", "Casa": None, "Barco": "Érica"}
        for i, (title, artist) in enumerate(mine.items()):
            add(title, artist, i)
        got = {o: [s["title"] for s in sort_songs(lib.songs(), o)] for o in ("artist", "title", "recent", "inventada")}
        want = ["Casa", "Zebra", "abelha", "Barco", "Água"]
        check("acento e minuscula no lugar certo; recentes sao as que entraram por ultimo",
              got == {"artist": want, "inventada": want, "title": ["abelha", "Água", "Barco", "Casa", "Zebra"],
                      "recent": ["Barco", "Casa", "Água", "abelha", "Zebra"]}, str(got))

        seen = _open_app(td, """
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
def named(it, name):
    return ([it] if it.objectName() == name else []) + [x for k in it.childItems() for x in named(k, name)]
def order(): return [ab.libraryOrder] + [s["title"] for s in ab.songs if s["id"] <= 5][:2]    # so as do teste: o app acha tambem as desta maquina
screen("library")
for w, h in ((1100, 720), (1920, 1080)):
    win.setWidth(w); win.setHeight(h); spin(0.3)
    bs = named(win.contentItem(), "orderButton")
    print("CABE", len(bs), max(b.mapToScene(QPointF(b.width(), 0)).x() for b in bs) <= w)
print("ORDEM", order())
c = bs[1].mapToScene(QPointF(bs[1].width() / 2, 20))
QTest.mouseClick(win, Qt.LeftButton, Qt.NoModifier, QPoint(round(c.x()), round(c.y()))); spin(0.2)
print("ORDEM", order())
bs[1].forceActiveFocus()
for cmd in ("right", "ok"): ab.remoteCommand.emit(cmd, {}); spin(0.2)
print("ORDEM", order(), store.last("library_ui")["order"])
""", db=td / "k.db")
        check("na TV: os tres botoes cabem, o clique e as setas do celular trocam a ordem, e ela fica salva",
              [ln for ln in seen if ln[:4] in ("CABE", "ORDE")] == ["CABE 3 True"] * 2 + [
                  "ORDEM ['artist', 'Casa', 'Zebra']", "ORDEM ['title', 'abelha', 'Água']", "ORDEM ['recent', 'Barco', 'Casa'] recent"], str(seen))
        back = _open_app(td, 'print("ABRE", ab.libraryOrder, ab.songs[0]["title"])', db=td / "k.db", settings={"library_ui": {"order": "recent"}})
        check("reabrir o app mantem a ordem escolhida", back == ["ABRE recent Barco"], str(back))

        for i in range(70):
            add(f"M{i:02}", "M", 100 + i)
        gs = GuestServer(lib, port=18793)
        gs.start()
        def page(order: str) -> list[str]:
            url = f"http://127.0.0.1:18793/api/songs?s={lib.session['token']}&order={order}"
            return [s["title"] for s in json.loads(urllib.request.urlopen(url, timeout=5).read())]
        new, title, plain = page("recent"), page("title"), page("")
        gs.stop()
        check("no celular a ordem vale antes do corte em 60 musicas",
              len(new) == 60 and new[:2] == ["M69", "M68"] and [t for t in title if t in mine][:2] == ["abelha", "Água"]
              and [t for t in plain if t in mine][0] == "Casa", f"{len(new)} {new[:2]}")


PARTS = {
    "musica": perform_checks, "caixa": speaker_checks, "dupla": duet_checks, "microfone": analyzer_checks,
    "pacote": package_checks, "fila": local_checks, "midia": media_checks, "pin": pin_trash_checks,
    "dados": data_checks, "janelas": window_checks, "chamada": call_checks, "festa": party_checks, "ranking": ranking_checks, "servidor": server_checks, "carga": load_checks,
    "fim": finish_checks, "letra": lyric_checks, "voz": voice_checks, "tela": display_checks, "qml": qml_checks,
    "feedback": feedback_checks, "ordem": order_checks, "vez": turn_checks, "linhas": line_checks,
    "celular": phone_checks, "mudo": mute_checks, "som": sound_checks,
    "sala": room_checks,
}


def _run_part(name: str) -> tuple[str, int, int, str]:
    """Uma parte em processo proprio: (texto, verificacoes, falhas, nome)."""
    import subprocess
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).resolve()), name], text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=300)
        out, code = r.stdout, r.returncode
    except subprocess.TimeoutExpired as e:
        out, code = f"{e.stdout or ''}\n  FALHOU  a parte {name} nao terminou em 5 minutos", 1
    lines = out.splitlines()
    done = sum(ln.startswith(("  ok   ", "  FALHOU  ")) for ln in lines)
    bad = sum(ln.startswith("  FALHOU  ") for ln in lines)
    return "\n".join(ln for ln in lines if not ln.startswith("parte ")), done, max(bad, int(code != 0)), name


def main(names: list[str]) -> int:
    unknown = [n for n in names if n not in PARTS]
    if unknown:
        print(f"parte desconhecida: {', '.join(unknown)}. Existem: {', '.join(PARTS)}")
        return 2
    if names:
        for n in names:
            PARTS[n]()
        print(f"\nparte {', '.join(names)}: {'TUDO OK' if not FAILS else str(len(FAILS)) + ' falha(s): ' + ', '.join(FAILS)}")
        return 1 if FAILS else 0

    from concurrent.futures import ThreadPoolExecutor
    t0, total, broken = time.time(), 0, []
    # metade dos nucleos: as partes medem tempo, maquina cheia daria falso erro
    with ThreadPoolExecutor(max(2, min(8, (os.cpu_count() or 4) // 2))) as pool:
        for text, done, bad, name in pool.map(_run_part, PARTS):
            print(text.rstrip(), flush=True)
            total += done
            if bad:
                broken.append(f"{name} ({bad})")
    print(f"\n{total} verificacoes em {time.time() - t0:.0f} s. "
          + ("TUDO OK" if not broken else "FALHAS em: " + ", ".join(broken)))
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
