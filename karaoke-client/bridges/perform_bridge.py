"""Ponte da tela de execucao.

Estados (FRONTEND.md 7.2): empty, loading, ready, playing, paused, finishing,
finished, error.

As notas da referencia vao para o QML UMA vez, no carregamento (notesModel).
A cada quadro de video so trafega o que muda: tempo, altura do usuario,
rastro curto, nota ao vivo. Notas julgadas saem pelo sinal noteJudged, uma
por vez, para o QML mudar a cor so daquela barra.
"""

from __future__ import annotations

import bisect
import math
import os
import threading
from pathlib import Path

import numpy as np
from PySide6.QtCore import Property, QObject, Signal, Slot

from engine import package as pkgmod
from engine.player import DemoPlayer, Player
from engine.voicefx import VoiceParams
from scoring import DEFAULT_DIFFICULTY, DIFFICULTIES, DIFFICULTY_LABEL
from engine.session import PerformSession, drop_crosstalk

DEFAULT_PACKAGE = Path(__file__).resolve().parents[2] / "preparado"
GLOW_FULL_S = 1.2          # acerto sustentado ate o brilho maximo
LYRIC_LEAD_S = 0.6         # a linha acende um pouco antes da primeira palavra


MERGE_LINES_S = 0.6   # linhas que comecam mais perto que isto viram uma so na tela


def display_lines(lines: list[dict]) -> list[dict]:
    """Linhas da letra como aparecem na tela. Linha que comeca menos de
    MERGE_LINES_S depois da anterior (voz e coro quase juntos, como no
    Xamego) entra na mesma linha: sozinha, ela ficaria 0,2 s na tela e
    ninguem leria. Os tempos das palavras ficam em ordem crescente."""
    out: list[dict] = []
    for l in sorted(lines, key=lambda x: x["start"]):
        words = [{"t": w["t"], "e": w["e"], "w": w["w"]} for w in l["words"]]
        if not words:
            continue
        cur = {"start": l["start"], "end": l["end"], "ok": l.get("ok", True),
               "transcribed": l.get("origin") == "transcrita", "words": words}
        if out and cur["start"] - out[-1]["start"] < MERGE_LINES_S:
            prev = out[-1]
            prev["words"] = prev["words"] + words
            prev["end"] = max(prev["end"], cur["end"])
            prev["ok"] = prev["ok"] and cur["ok"]
            prev["transcribed"] = prev["transcribed"] or cur["transcribed"]
        else:
            out.append(cur)
    for l in out:
        t = l["start"]
        for w in l["words"]:
            w["t"] = max(w["t"], t)
            w["e"] = max(w["e"], w["t"])
            t = w["t"]
    return out


class PerformBridge(QObject):
    stateChanged = Signal()
    songChanged = Signal()
    frameChanged = Signal()
    noteJudged = Signal(int, float, bool, int)  # indice, qualidade 0..1, acerto, quem (0 ou 1)
    resultChanged = Signal()
    _loaded = Signal(object)                  # da thread de carga para a UI
    _scored = Signal(object)                  # da thread de nota final para a UI

    def __init__(self, audio, package_dir: Path | None = None) -> None:
        super().__init__()
        self.prefetch = None   # chamado antes de carregar (modo servidor)
        self._audio = audio
        self._dir = Path(package_dir) if package_dir else DEFAULT_PACKAGE
        self._state = "empty"
        self._error = ""
        self._pkg: pkgmod.SongPackage | None = None
        self._player = None
        self._session: PerformSession | None = None
        self._session2: PerformSession | None = None   # modo dupla
        self._singer2 = ""                              # "" = solo
        self._snap2: dict = {}
        self._snap: dict = {}
        self._time = 0.0
        self._result: dict = {}
        mix = audio._store.last("mix", {}) or {}
        self._instr = float(mix.get("instrumental", 0.8))
        self._guide = float(mix.get("guide", 0.0))
        self._store = audio._store
        # retorno do microfone e efeitos: valem na hora, inclusive no meio da musica
        self.voice = VoiceParams.from_dict(self._store.last("voice", {}))
        self._mon_ms = 0.0
        lvl = self._store.last("difficulty", DEFAULT_DIFFICULTY)
        self.difficulty = lvl if lvl in DIFFICULTIES else DEFAULT_DIFFICULTY
        self._singer = "Você"
        self._lyric_starts: list[float] = []
        self._lyric_index = -1
        self._loaded.connect(self._on_loaded)
        self._scored.connect(self._on_scored)

    # ---- estado -----------------------------------------------------------

    def _set_state(self, s: str, error: str = "") -> None:
        self._state, self._error = s, error
        self.stateChanged.emit()

    @Property(str, notify=stateChanged)
    def state(self) -> str:
        return self._state

    @Property(str, notify=stateChanged)
    def error(self) -> str:
        return self._error

    @Property(str, notify=stateChanged)
    def packageDir(self) -> str:
        return str(self._dir)

    # ---- carregamento -----------------------------------------------------

    @Slot()
    def load(self) -> None:
        self.loadFrom(str(self._dir))

    @Slot(str)
    def loadFrom(self, path: str) -> None:
        if path.startswith("file:///"):
            path = path[8:]
        self._close()
        self._dir = Path(path)
        self._result = {}
        self.resultChanged.emit()
        try:
            cfg = self._audio.perform_config()
        except RuntimeError as e:
            self._set_state("error", str(e))
            return
        self._audio.stop()          # o teste de microfone solta o dispositivo
        self._set_state("loading")

        def work() -> None:
            try:
                if self.prefetch:            # modo servidor: baixa para o cache antes
                    self.prefetch(self._dir)
                pkg = pkgmod.load(self._dir, cfg["samplerate"])
                self._loaded.emit((pkg, cfg, None))
            except Exception as e:  # arquivo ausente, wav corrompido...
                self._loaded.emit((None, cfg, e))
        threading.Thread(target=work, daemon=True).start()

    def _on_loaded(self, payload) -> None:
        pkg, cfg, err = payload
        if err:
            self._set_state("error", f"Não foi possível carregar o pacote: {err}")
            return
        sr, hop = cfg["samplerate"], cfg["samplerate"] // 100
        mix = pkg.instrumental * self._instr
        if self._guide > 0 and pkg.guide is not None:
            mix = mix + pkg.guide * self._guide
        peak = float(np.max(np.abs(mix))) or 1.0
        if peak > 1.0:
            mix = mix / peak
        try:
            duet = bool(self._singer2)
            if duet and not cfg["demo"] and cfg.get("in2_index") is None:
                self._set_state("error", "Dupla precisa de um segundo microfone: escolha em "
                                         "Configurações > Microfone > Microfone 2")
                return
            if cfg["demo"]:
                speed = float(os.environ.get("KARAOKE_DEMO_SPEED", "1"))  # so para testes
                player = DemoPlayer(mix, pkg.guide, sr, hop, speed=speed, duet=duet)
            else:
                player = Player(mix.astype(np.float32), sr, cfg["in_index"], cfg["out_index"], hop,
                                in_device2=cfg.get("in2_index") if duet else None,
                                voice=self.voice)
            comp = player.latency_in_s + player.latency_out_s + cfg["offset_ms"] / 1000.0
            session = PerformSession(pkg, player, comp, cfg["rms_gate"], save=not cfg["demo"],
                                     difficulty=self.difficulty)
            session2 = None
            if duet:
                comp2 = player.latency_in2_s + player.latency_out_s + cfg["offset_ms"] / 1000.0
                session2 = PerformSession(pkg, player, comp2, cfg.get("rms_gate2"),
                                          save=not cfg["demo"], source=player.queue2, tag="-2",
                                          difficulty=self.difficulty)
            if not cfg["demo"]:
                # entrada + saida informadas pelo driver + o bloco de 10 ms
                self._mon_ms = (player.latency_in_s + player.latency_out_s) * 1000 + 10
                self.voiceChanged.emit()
            player.start()
            session.start()
            if session2:
                session2.start()
        except Exception as e:  # PortAudio: dispositivo ocupado, taxa recusada...
            self._set_state("error", f"Erro no dispositivo de áudio: {e}")
            return
        self._pkg, self._player, self._session = pkg, player, session
        self._session2, self._snap2 = session2, {}
        self._lyric_starts = [l["start"] for l in display_lines((pkg.lyrics or {}).get("lines", []))]
        self._lyric_index = -1
        self._time, self._snap = 0.0, {}
        self.songChanged.emit()
        self._set_state("ready")

    # ---- controle ---------------------------------------------------------

    @Slot()
    def play(self) -> None:
        if self._player and self._state in ("ready", "paused"):
            self._player.play()
            self._set_state("playing")

    @Slot()
    def togglePause(self) -> None:
        if self._state == "playing":
            self._player.pause()
            self._set_state("paused")
        elif self._state in ("ready", "paused"):
            self.play()

    @Slot()
    def restart(self) -> None:
        self.loadFrom(str(self._dir))

    @Slot()
    def finishNow(self) -> None:
        """Encerra antes do fim e calcula a nota do que foi cantado."""
        if self._state in ("playing", "paused"):
            self._player.pause()
            self._finish()

    def _finish(self) -> None:
        self._set_state("finishing")
        session, session2 = self._session, self._session2
        names = (self._singer, self._singer2)

        def work() -> None:
            try:
                session.drain()
                if session2 is None:
                    self._scored.emit((session.final(), None))
                    return
                session2.drain()
                a, b, info = drop_crosstalk(session.arrays(), session.comp_s,
                                            session2.arrays(), session2.comp_s, session.hop_s)
                r1, r2 = session.final(a), session2.final(b)
                r1["duet"] = {
                    "singer1": names[0], "singer2": names[1], "r2": r2,
                    # soma das duas notas: pedido do usuario (vai ate 200)
                    "sum": round(float(r1["total"]) + float(r2["total"]), 1),
                    "crosstalk": info,
                }
                self._scored.emit((r1, None))
            except Exception as e:
                self._scored.emit((None, e))
        threading.Thread(target=work, daemon=True).start()

    def _on_scored(self, payload) -> None:
        result, err = payload
        if self._player:
            self._player.close()
        self._player = None
        if err:
            msg = ("A música terminou antes de dar para calcular a nota (nenhum som do microfone)"
                   if "nenhum quadro" in str(err) else f"Não foi possível calcular a nota: {err}")
            self._set_state("error", msg)
            return
        self._result = result
        self.resultChanged.emit()
        self._set_state("finished")

    def _close(self) -> None:
        if self._session:
            self._session.stop()
        if self._session2:
            self._session2.stop()
        self._session2 = None
        if self._player:
            self._player.close()
        self._session = self._player = None

    @Slot()
    def shutdown(self) -> None:
        self._close()

    @Slot(float)
    def setGuide(self, v: float) -> None:
        self._guide = max(0.0, min(1.0, v))

    @Slot(float, float)
    def setMix(self, instrumental: float, guide: float) -> None:
        """Vale a partir da proxima carga: a mistura e feita uma vez, antes de
        tocar, para o callback de audio so copiar."""
        self._instr = max(0.0, min(1.0, instrumental))
        self._guide = max(0.0, min(1.0, guide))

    # ---- voz no fone e dificuldade ------------------------------------------

    voiceChanged = Signal()

    def _save_voice(self) -> None:
        v = self.voice
        self._store.set_last(voice={"monitor": v.monitor, "volume": v.volume,
                                    "echo": v.echo, "tune": v.tune, "boost": v.boost})
        self.voiceChanged.emit()

    @Property(bool, notify=voiceChanged)
    def monitorOn(self) -> bool:
        return self.voice.monitor

    @Property(float, notify=voiceChanged)
    def monitorVolume(self) -> float:
        return self.voice.volume

    @Property(float, notify=voiceChanged)
    def echoAmount(self) -> float:
        return self.voice.echo

    @Property(float, notify=voiceChanged)
    def tuneAmount(self) -> float:
        return self.voice.tune

    @Property(bool, notify=voiceChanged)
    def boostOn(self) -> bool:
        return self.voice.boost

    @Slot(bool)
    def setBoostOn(self, on: bool) -> None:
        self.voice.boost = bool(on)
        self._save_voice()

    @Property(float, notify=voiceChanged)
    def monitorLatencyMs(self) -> float:
        """Atraso do retorno medido no ultimo dispositivo aberto (0 = ainda nao)."""
        return self._mon_ms

    @Slot(bool)
    def setMonitorOn(self, on: bool) -> None:
        self.voice.monitor = bool(on)
        self._save_voice()

    @Slot(float)
    def setMonitorVolume(self, v: float) -> None:
        self.voice.volume = round(max(0.0, min(2.0, v)), 2)   # ate 200%
        self._save_voice()

    @Slot(float)
    def setEchoAmount(self, v: float) -> None:
        self.voice.echo = round(max(0.0, min(1.0, v)), 2)
        self._save_voice()

    @Slot(float)
    def setTuneAmount(self, v: float) -> None:
        self.voice.tune = round(max(0.0, min(1.0, v)), 2)
        self._save_voice()

    difficultyChanged = Signal()

    @Property(str, notify=difficultyChanged)
    def difficultyLevel(self) -> str:
        return self.difficulty

    @Property(str, notify=difficultyChanged)
    def difficultyName(self) -> str:
        return DIFFICULTY_LABEL[self.difficulty]

    @Property("QVariantList", constant=True)
    def difficultyOptions(self) -> list:
        return [{"key": k, "label": DIFFICULTY_LABEL[k]} for k in ("facil", "medio", "dificil", "muito_dificil")]

    @Slot(str)
    def setDifficulty(self, level: str) -> None:
        """Vale a partir da proxima musica (a nota em curso nao muda de regra)."""
        if level in DIFFICULTIES and level != self.difficulty:
            self.difficulty = level
            self._store.set_last(difficulty=level)
            self.difficultyChanged.emit()

    singerChanged = Signal()

    @Property(str, notify=singerChanged)
    def singer(self) -> str:
        return self._singer

    @Slot(str)
    def setSinger(self, name: str) -> None:
        self._singer = name or "Você"
        self.singerChanged.emit()

    @Property(str, notify=singerChanged)
    def singer2(self) -> str:
        return self._singer2

    @Property(bool, notify=singerChanged)
    def duet(self) -> bool:
        return bool(self._singer2)

    @Slot(str)
    def setSinger2(self, name: str) -> None:
        """Nome da segunda pessoa; vazio = solo. Vale na proxima carga."""
        self._singer2 = (name or "").strip()
        self.singerChanged.emit()

    # ---- tique por quadro de video ----------------------------------------

    @Slot()
    def tick(self) -> None:
        if not self._player or not self._session:
            return
        self._time = self._player.heard_time()
        # Linha ativa: entra LYRIC_LEAD_S antes de ser cantada, para dar tempo de ler
        t = self._time - self.lyricOffsetMs / 1000.0 + LYRIC_LEAD_S
        self._lyric_index = bisect.bisect_right(self._lyric_starts, t) - 1
        s = self._session.snapshot()
        self._snap = s
        for k, q, hit in s["judged"]:
            self.noteJudged.emit(k, q, hit, 0)
        if self._session2:
            s2 = self._session2.snapshot()
            self._snap2 = s2
            for k, q, hit in s2["judged"]:
                self.noteJudged.emit(k, q, hit, 1)
        self.frameChanged.emit()
        if self._state == "playing" and self._player.finished.is_set():
            self._finish()

    # ---- musica (muda so no carregamento) -----------------------------------

    @Property(str, notify=songChanged)
    def title(self) -> str:
        if self._pkg and self._pkg.lyrics and self._pkg.lyrics.get("source", {}).get("title"):
            return self._pkg.lyrics["source"]["title"]
        return self._pkg.title if self._pkg else ""

    @Property(str, notify=songChanged)
    def artist(self) -> str:
        if self._pkg and self._pkg.lyrics and self._pkg.lyrics.get("source", {}).get("artist"):
            return self._pkg.lyrics["source"]["artist"]
        return self._pkg.artist if self._pkg else ""

    @Property(float, notify=songChanged)
    def duration(self) -> float:
        return self._pkg.duration if self._pkg else 0.0

    @Property("QVariantList", notify=songChanged)
    def notes(self) -> list:
        if not self._pkg:
            return []
        return [{"s": float(n.start), "d": float(n.duration), "m": float(n.midi)} for n in self._pkg.notes]

    @Property(float, notify=songChanged)
    def midiLow(self) -> float:
        if not self._pkg or not self._pkg.notes:
            return 48.0
        return float(np.percentile([n.midi for n in self._pkg.notes], 2))

    @Property(float, notify=songChanged)
    def midiHigh(self) -> float:
        if not self._pkg or not self._pkg.notes:
            return 72.0
        return float(np.percentile([n.midi for n in self._pkg.notes], 98))

    @Property(float, notify=songChanged)
    def firstNoteStart(self) -> float:
        return self._pkg.notes[0].start if self._pkg and self._pkg.notes else 0.0

    @Property(bool, notify=songChanged)
    def hasLyrics(self) -> bool:
        return bool(self._pkg and self._pkg.lyrics and self._pkg.lyrics.get("lines"))

    @Property("QVariantList", notify=songChanged)
    def lyricLines(self) -> list:
        """[{start, ok, words: [{t, w}]}], uma vez por musica."""
        if not self.hasLyrics:
            return []
        return display_lines(self._pkg.lyrics["lines"])

    @Property("QVariantMap", notify=songChanged)
    def lyricCheck(self) -> dict:
        if not self.hasLyrics:
            return {}
        c = self._pkg.lyrics.get("check", {})
        return {"lines": c.get("lines", 0), "linesOk": c.get("lines_ok", 0),
                "source": self._pkg.lyrics.get("source", {}).get("kind", "")}

    # Ajuste fino da letra, por musica, salvo no settings.json do cliente.
    lyricOffsetChanged = Signal()

    def _lyric_key(self) -> str:
        return f"letra|{self._dir.resolve()}"

    @Property(float, notify=lyricOffsetChanged)
    def lyricOffsetMs(self) -> float:
        return float(self._audio._store.device(self._lyric_key()).get("lyric_offset_ms", 0.0))

    @Slot(float)
    def nudgeLyrics(self, ms: float) -> None:
        v = round(self.lyricOffsetMs + ms, 0)
        self._audio._store.set_device(self._lyric_key(), lyric_offset_ms=v)
        self.lyricOffsetChanged.emit()

    # ---- tempo real ---------------------------------------------------------

    @Property(float, notify=frameChanged)
    def time(self) -> float:
        return self._time

    @Property(int, notify=frameChanged)
    def lyricIndex(self) -> int:
        return self._lyric_index

    @Property(bool, notify=frameChanged)
    def voiced(self) -> bool:
        return not math.isnan(self._snap.get("disp", math.nan))

    @Property(float, notify=frameChanged)
    def userMidi(self) -> float:
        d = self._snap.get("disp", math.nan)
        return 0.0 if math.isnan(d) else d

    @Property(float, notify=frameChanged)
    def cents(self) -> float:
        return self._snap.get("cents", 0.0)

    @Property(int, notify=frameChanged)
    def currentNote(self) -> int:
        return self._snap.get("curNote", -1)

    @Property(float, notify=frameChanged)
    def glow(self) -> float:
        return min(1.0, self._snap.get("streak", 0.0) / GLOW_FULL_S)

    @Property(float, notify=frameChanged)
    def liveScore(self) -> float:
        return self._snap.get("live", 0.0)

    @Property(bool, notify=frameChanged)
    def bleedWarn(self) -> bool:
        """Microfone ouvindo a caixa (session.BleedWatch), ao vivo."""
        return bool(self._snap.get("bleedWarn", False))

    @Property(int, notify=frameChanged)
    def combo(self) -> int:
        return self._snap.get("combo", 0)

    @Property("QVariantList", notify=frameChanged)
    def trail(self) -> list:
        """Rastro curto: [segundos antes de agora, midi], 0 onde nao houve voz."""
        now = self._time
        return [[now - t, 0.0 if math.isnan(m) else m] for t, m in self._snap.get("trail", [])]

    # ---- segunda pessoa (dupla) ----------------------------------------------

    @Property("QVariantList", notify=frameChanged)
    def trail2(self) -> list:
        now = self._time
        return [[now - t, 0.0 if math.isnan(m) else m] for t, m in self._snap2.get("trail", [])]

    @Property(float, notify=frameChanged)
    def userMidi2(self) -> float:
        d = self._snap2.get("disp", math.nan)
        return 0.0 if math.isnan(d) else d

    @Property(float, notify=frameChanged)
    def cents2(self) -> float:
        return self._snap2.get("cents", 0.0)

    @Property(float, notify=frameChanged)
    def liveScore2(self) -> float:
        return self._snap2.get("live", 0.0)

    @Property(int, notify=frameChanged)
    def combo2(self) -> int:
        return self._snap2.get("combo", 0)

    @Property(bool, notify=frameChanged)
    def bleedWarn2(self) -> bool:
        return bool(self._snap2.get("bleedWarn", False))

    # ---- resultado ----------------------------------------------------------

    @Property("QVariantMap", notify=resultChanged)
    def result(self) -> dict:
        r = {k: v for k, v in self._result.items() if k != "per_note"}
        if self._result.get("per_note"):
            worst = sorted((e for e in self._result["per_note"] if e.get("cents") is not None),
                           key=lambda e: -abs(e["cents"]))[:5]
            r["worst"] = worst
        return r
