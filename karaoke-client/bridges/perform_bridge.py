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
import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import Property, QObject, Signal, Slot

from engine import package as pkgmod, plain
from engine.player import SOUND_GONE_S, DemoPlayer, Mix, Player
from engine.voicefx import VoiceParams
from scoring import DIFFICULTIES, DIFFICULTY_LABEL
from engine.session import NoSound, PerformSession, duet_scores

DEFAULT_PACKAGE = Path(__file__).resolve().parents[2] / "preparado"
# Nivel de quem nunca escolheu um: numa festa, no "muito_dificil" uma pessoa comum
# fica perto de 18, e aqui perto de 83. Nota antiga sem nivel continua valendo como
# "muito_dificil" (scoring.DEFAULT_DIFFICULTY), que e como ela foi calculada.
FIRST_DIFFICULTY = "muito_facil"
GLOW_FULL_S = 1.2          # acerto sustentado ate o brilho maximo
MIC_WAIT_S = 5.0           # dupla: quanto esperar pelo som de cada microfone antes de avisar
LYRIC_LEAD_S = 0.6         # a linha entra ate este tanto antes da primeira palavra
LINE_FADE_S = 0.15         # quanto a linha que sai ainda se le depois da troca (LyricBlock)
LONG_WORD_S = 8.0          # palavra "cantada" por mais que isto: o fim foi mal medido
SOUND_LOST = ("Confira se o microfone e a caixa de som estão ligados e com o cabo no lugar. "
              "Continuar volta deste ponto, e a nota até aqui está valendo.")


MERGE_LINES_S = 0.6   # linhas que comecam mais perto que isto viram uma so na tela


def display_lines(lines: list[dict]) -> list[dict]:
    """Linhas da letra como aparecem na tela. Linha que comeca menos de
    MERGE_LINES_S depois da anterior (voz e coro quase juntos, como no
    Xamego) entra na mesma linha: sozinha, ela ficaria 0,2 s na tela e
    ninguem leria. Os tempos das palavras ficam em ordem crescente."""
    out: list[dict] = []
    for l in sorted(lines, key=lambda x: x["start"]):
        # "sy": tempos das silabas (botao "Silabas"), quando a letra tem
        words = [{"t": w["t"], "e": w["e"], "w": w["w"], **({"sy": w["sy"]} if w.get("sy") else {})}
                 for w in l["words"]]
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
            if "sy" in w:                 # silabas acompanham o ajuste da palavra
                sy, c = [], w["t"]
                for n, a, b in w["sy"]:
                    a = max(a, c)
                    b = max(b, a)
                    sy.append([n, a, b])
                    c = b
                w["sy"] = sy
            t = w["t"]
    return out



def enter_times(lines: list[dict]) -> list[float]:
    """Quando cada linha da tela toma o lugar da anterior: ate LYRIC_LEAD_S antes de
    ser cantada, para dar tempo de ler, mas so depois que a anterior foi cantada
    inteira. Com a troca sempre 0,6 s antes, uma em cada nove palavras sumia antes da
    hora (medido em 51 musicas, 23/12/2026). Linhas cantadas ao mesmo tempo trocam
    quando a segunda comeca."""
    out: list[float] = []
    sung = -math.inf                # ate quando a linha anterior ainda faz falta
    for l in lines:
        s = l["start"]
        out.append(min(s, max(s - LYRIC_LEAD_S, sung)))
        sung = max(min(w["e"], w["t"] + LONG_WORD_S) - min(LINE_FADE_S, (w["e"] - w["t"]) / 2)
                   for w in l["words"])
    return out


def add_pieces(lines: list[dict], midi=None, hop: float = 0.01) -> list[dict]:
    """Poe em cada linha da tela as silabas ("pieces"): a legenda anda
    silaba por silaba em toda musica. Tempo medido pelo botao "Silabas"
    quando houver; senao repartido na hora e encaixado nos comecos de nota da
    voz original. Com a voz original tambem marca nota segurada (traco),
    melisma e respiro."""
    import syllables
    lang = syllables.guess_lang(" ".join(w["w"] for l in lines for w in l["words"]))
    onsets = syllables.note_onsets(midi, hop) if midi is not None else None
    for l in lines:
        l["pieces"] = syllables.line_pieces(l["words"], lang, midi, hop, onsets)
    return lines


CUE_GAP_S = 8.0      # silencio de voz a partir do qual vale a deixa de volta


def solo_cues(notes) -> list[dict]:
    """Trechos sem canto de CUE_GAP_S ou mais, depois da primeira nota (a
    introducao tem a barra propria)."""
    out = []
    for a, b in zip(notes, notes[1:]):
        if b.start - a.end >= CUE_GAP_S:
            out.append({"from": float(a.end), "to": float(b.start)})
    return out

class PerformBridge(QObject):
    stateChanged = Signal()
    songChanged = Signal()
    frameChanged = Signal()
    noteJudged = Signal(int, float, bool, int)  # indice, qualidade 0..1, acerto, quem (0 ou 1)
    resultChanged = Signal()
    notice = Signal(str)                      # aviso curto na tela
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
        self._gen = 0                 # numero da carga: resultado de carga antiga e descartado
        self._session: PerformSession | None = None
        self._session2: PerformSession | None = None   # modo dupla
        self._singer2 = ""                              # "" = solo
        self._snap2: dict = {}
        self._mic_warning = ""                          # dupla: um dos microfones esta sem som
        self._sound_lost = ""                           # o som parou no meio: o que fazer
        self._gone_at = 0.0                             # desde quando a placa nao da sinal
        self._look_again = False                        # procurar aparelhos antes da proxima carga
        self._pair = ("", "")                           # microfone e saida em uso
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
        self._room = bool(self._store.last("room", False))   # o microfone ouve a caixa de som
        self._room_said = ""                                  # como foi na ultima musica
        lvl = self._store.last("difficulty", FIRST_DIFFICULTY)
        self.difficulty = lvl if lvl in DIFFICULTIES else FIRST_DIFFICULTY
        self._singer = "Você"
        self._key = 0                 # ajuste de tom desta musica para quem canta
        self._keep_key = False
        self._lyric_enter: list[float] = []             # quando cada linha entra (enter_times)
        self._lyric_index = -1
        self._loaded.connect(self._on_loaded)
        self._scored.connect(self._on_scored)

    # ---- estado -----------------------------------------------------------

    def _set_state(self, s: str, error: str = "", lost: str = "") -> None:
        self._state, self._error, self._sound_lost = s, error, lost
        self.stateChanged.emit()

    @Property(str, notify=stateChanged)
    def state(self) -> str:
        return self._state

    @Property(str, notify=stateChanged)
    def error(self) -> str:
        return self._error

    @Property(str, notify=stateChanged)
    def soundLost(self) -> str:
        """Pausada porque o som parou (cabo solto, TV desligada): o que fazer, ou ""."""
        return self._sound_lost

    @Property(str, notify=stateChanged)
    def packageDir(self) -> str:
        return str(self._dir)

    @property
    def take(self) -> int:
        """Numero desta musica: muda quando outra abre, ou a mesma recomeca."""
        return self._gen

    # ---- carregamento -----------------------------------------------------

    @Slot()
    def load(self) -> None:
        self.loadFrom(str(self._dir))

    @Slot(str)
    def loadFrom(self, path: str) -> None:
        if path.startswith("file:///"):
            path = path[8:]
        self._close()
        if not self._keep_key:
            self._key = self._saved_key(Path(path))
        self._keep_key = False
        other = Path(path) != self._dir
        self._dir = Path(path)
        # Nada de quem cantou antes fica na tela de quem e chamado: a pontuacao e
        # as barras coloridas iam ate a musica comecar, o titulo ate carregar (23/12/2026)
        self._time, self._lyric_index, self._snap, self._snap2, self._mic_warning = 0.0, -1, {}, {}, ""
        if other and self._pkg:          # mesma musica (tom novo, de novo): o titulo fica
            self._pkg, self._lyric_enter = None, []
            self.songChanged.emit()
        self.frameChanged.emit()
        self.keyChanged.emit()
        self._result = {}
        self.resultChanged.emit()
        self._audio.stop()          # o teste de microfone solta o dispositivo
        try:
            if self._look_again:    # o som falhou agora ha pouco: o aparelho pode ter voltado
                self._look_again = False
                self._audio.rescan()
            cfg = self._audio.perform_config()
        except Exception as e:
            self._sound_error(e)
            return
        self._set_state("loading")
        # A thread leva copia do que carregar: com self._dir e self._key lidos la
        # dentro, duas cargas seguidas abriam dois audios, e fechar o app durante
        # a carga deixava um tocando sozinho (reproduzido em 22/12/2026)
        gen, d, key = self._gen, self._dir, self._key

        def work() -> None:
            try:
                if self.prefetch:            # modo servidor: baixa para o cache antes
                    self.prefetch(d)
                if gen != self._gen:
                    return
                pkg = pkgmod.load(d, cfg["samplerate"], semitones=key)
                self._loaded.emit((gen, pkg, Mix(pkg.instrumental, pkg.guide), cfg, None))
            except Exception as e:  # arquivo ausente, wav corrompido...
                self._loaded.emit((gen, None, None, cfg, e))
        threading.Thread(target=work, daemon=True).start()

    def _on_loaded(self, payload) -> None:
        gen, pkg, mix, cfg, err = payload
        if gen != self._gen:        # outra musica foi escolhida, ou a tela fechou
            return
        if err:
            self._set_state("error", plain.song(err))
            return
        sr, hop = cfg["samplerate"], cfg["samplerate"] // 100
        mix.set_gains(self._instr, self._guide, ramp=False)
        player = session = session2 = None
        try:
            duet = bool(self._singer2)
            room = self._room and not cfg["demo"]
            unmix = room and not duet                # dupla: cada um no seu microfone, como sempre
            if duet and not cfg["demo"] and cfg.get("in2_index") is None:
                self._set_state("error", "Dupla precisa de um segundo microfone: escolha em "
                                         "Configurações > Microfone > Microfone 2")
                return
            if cfg["demo"]:
                speed = float(os.environ.get("KARAOKE_DEMO_SPEED", "1"))  # so para testes
                player = DemoPlayer(mix, pkg.guide, sr, hop, speed=speed, duet=duet)
            else:
                player = Player(mix, sr, cfg["in_index"], cfg["out_index"], hop,
                                in_device2=cfg.get("in2_index") if duet else None,
                                voice=self.voice, room=room, tap=unmix)
            comp = player.latency_in_s + player.latency_out_s + cfg["offset_ms"] / 1000.0
            session = PerformSession(pkg, player, comp, cfg["rms_gate"], save=not cfg["demo"],
                                     difficulty=self.difficulty, unmix=unmix)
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
            self._player, self._session, self._session2 = player, session, session2
            self._close()               # o que chegou a abrir nao fica preso
            self._sound_error(e)
            return
        self._pkg, self._player, self._session = pkg, player, session
        self._session2, self._pair = session2, self._audio.pair()
        self._lyric_enter = enter_times(display_lines((pkg.lyrics or {}).get("lines", [])))
        self.songChanged.emit()
        self._set_state("ready")

    def _sound_error(self, e: Exception) -> None:
        self._look_again = True
        self._set_state("error", plain.sound(e, "toque em Recomeçar"))

    # ---- controle ---------------------------------------------------------

    @Slot(result=bool)
    def reopen(self) -> bool:
        """Antes de continuar: se a placa sumiu, abre de novo no ponto em que a musica
        parou, com a nota ate ali. False: ainda nao deu, e o motivo esta na tela."""
        old, new = self._player, None
        if old is None or self._state not in ("ready", "paused"):
            return False
        if not old.gone:
            return True
        old.close()                                  # so da para procurar com tudo fechado
        try:
            self._audio.rescan()
            cfg = self._audio.perform_config()
            if cfg["samplerate"] != old.samplerate:
                raise RuntimeError("o som só voltou por outro aparelho. Ligue o de antes e toque em Continuar, "
                                   "ou toque em Recomeçar para cantar por este")
            # microfone 2 que nao voltou nao segura a musica: a tela torna a avisar
            new = Player(old.mix, old.samplerate, cfg["in_index"], cfg["out_index"], old.hop,
                         in_device2=cfg["in2_index"] if self._session2 else None, voice=self.voice,
                         room=old.room, tap=old.tap)
            new.start()
            new.take_over(old)
        except Exception as e:
            if new:
                new.close()
            self._set_state("paused", lost=plain.sound(e, "toque em Continuar"))
            return False
        self._player = new
        for s in (self._session, self._session2):
            if s:
                s.player = new
        self._mon_ms = (new.latency_in_s + new.latency_out_s) * 1000 + 10
        self.voiceChanged.emit()
        self._mic_warning = ""
        self._set_state(self._state)
        before, self._pair = self._pair, self._audio.pair()
        other = [now for now, was in zip(self._pair, before) if now != was]
        if other:
            self.notice.emit(f"O som voltou por outro aparelho: {' e '.join(other)}")
        return True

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
        names, gen = (self._singer, self._singer2), self._gen

        def work() -> None:
            try:
                session.drain()
                if session2 is None:
                    self._scored.emit((gen, session.final(), None))
                    return
                session2.drain()
                r1, r2, info = duet_scores(session, session2)
                r1["duet"] = {
                    "singer1": names[0], "singer2": names[1], "r2": r2,
                    # soma das duas notas: pedido do usuario (vai ate 200)
                    "sum": round(float(r1["total"]) + float(r2["total"]), 1),
                    "crosstalk": info,
                }
                self._scored.emit((gen, r1, None))
            except Exception as e:
                self._scored.emit((gen, None, e))
        threading.Thread(target=work, daemon=True).start()

    def _on_scored(self, payload) -> None:
        gen, result, err = payload
        if gen != self._gen:        # recomecou ou trocou de musica enquanto calculava
            return
        self._drop_player()
        if err:
            msg = ("A música terminou antes de dar para calcular a nota (nenhum som do microfone)"
                   if isinstance(err, NoSound) else
                   f"Não consegui calcular a nota desta vez. ({type(err).__name__})")
            self._set_state("error", msg)
            return
        self._result = result
        self._say_room(result.get("room"))
        self.resultChanged.emit()
        self._set_state("finished")

    def _close(self) -> None:
        self._gen += 1              # carga ou nota em andamento deixa de valer
        if self._session and self._session.started:
            self._session.stop()
        if self._session2 and self._session2.started:
            self._session2.stop()
        self._session = self._session2 = None
        self._drop_player()

    def _drop_player(self) -> None:
        if self._player:
            self._look_again |= self._player.gone       # a proxima musica procura os aparelhos antes
            self._player.close()
        self._player = None

    @Slot()
    def shutdown(self) -> None:
        self._close()

    def release(self) -> None:
        """Solta a placa de som sem trocar de musica (procurar aparelhos)."""
        self._close()

    @Slot(float, float)
    def setMix(self, instrumental: float, guide: float) -> None:
        """Volume da musica e da voz original: vale na hora, inclusive tocando."""
        self._instr = max(0.0, min(1.0, instrumental))
        self._guide = max(0.0, min(1.0, guide))
        if self._player:
            self._player.mix.set_gains(self._instr, self._guide)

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

    # ---- ouvir a caixa de som (engine/unmix.py) ------------------------------

    roomChanged = Signal()

    @Property(bool, notify=roomChanged)
    def roomOn(self) -> bool:
        return self._room

    @Slot(bool)
    def setRoomOn(self, on: bool) -> None:
        """Vale a partir da proxima musica: o microfone abre de outro jeito."""
        self._room, self._room_said = bool(on), ""
        self._store.set_last(room=self._room)
        self.roomChanged.emit()

    @Property(str, notify=roomChanged)
    def roomReport(self) -> str:
        """Como o microfone ouviu a caixa na ultima musica, ou ""."""
        return self._room_said

    def _say_room(self, r: dict | None) -> None:
        if r is None or r.get("short"):
            return
        if not r.get("found"):
            self._room_said = ("Na última música não achei o som da caixa neste microfone, e a nota saiu do jeito "
                               "comum. Confira em Configurações > Microfone se a entrada é o microfone do notebook.")
            self.notice.emit("Não ouvi a caixa de som pelo microfone. Veja Configurações > Áudio")
        elif r.get("clipped", 0) > 0.002:
            self._room_said = ("Na última música o som chegou estourado ao microfone. Afaste o notebook da caixa ou "
                               "baixe o volume dela.")
            self.notice.emit("O som da caixa chega estourado ao notebook. Afaste os dois um pouco")
        else:
            self._room_said = (f"Na última música ouvi bem a caixa: o som dela levou {r['delay_ms']:.0f} ms para "
                               "chegar ao microfone, e isso já entrou na conta.")
        self.roomChanged.emit()

    difficultyChanged = Signal()

    @Property(str, notify=difficultyChanged)
    def difficultyLevel(self) -> str:
        return self.difficulty

    @Property(str, notify=difficultyChanged)
    def difficultyName(self) -> str:
        return DIFFICULTY_LABEL[self.difficulty]

    @Property("QVariantList", constant=True)
    def difficultyOptions(self) -> list:
        return [{"key": k, "label": DIFFICULTY_LABEL[k]} for k in ("muito_facil", "facil", "medio", "dificil", "muito_dificil")]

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

    # ---- ajuste de tom ------------------------------------------------------
    keyChanged = Signal()

    def _key_id(self, d: Path) -> str:
        return f"{' '.join(self._singer.lower().split())}|{Path(d).name}"

    def _saved_key(self, d: Path) -> int:
        """Tom escolhido da ultima vez por esta pessoa nesta musica."""
        try:
            return int((self._store.last("keys", {}) or {}).get(self._key_id(d), 0))
        except (TypeError, ValueError):
            return 0

    @Property(int, notify=keyChanged)
    def key(self) -> int:
        return self._key

    @Property(int, constant=True)
    def keyMax(self) -> int:
        return pkgmod.keyshift.MAX_SEMITONES

    @Slot(int)
    def setKey(self, semitones: int) -> None:
        """Muda o tom antes de comecar (recarrega a musica no tom novo; a
        primeira vez em cada tom leva alguns segundos, depois fica guardado)."""
        n = max(-pkgmod.keyshift.MAX_SEMITONES, min(pkgmod.keyshift.MAX_SEMITONES, int(semitones)))
        if n == self._key or self._state not in ("ready", "error"):
            return
        self._key = n
        keys = dict(self._store.last("keys", {}) or {})
        if n:
            keys[self._key_id(self._dir)] = n
        else:
            keys.pop(self._key_id(self._dir), None)
        self._store.set_last(keys=keys)
        self._keep_key = True
        self.keyChanged.emit()
        self.loadFrom(str(self._dir))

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
        t = self._time - self.lyricOffsetMs / 1000.0
        self._lyric_index = bisect.bisect_right(self._lyric_enter, t) - 1
        s = self._session.snapshot()
        self._snap = s
        for k, q, hit in s["judged"]:
            self.noteJudged.emit(k, q, hit, 0)
        if self._session2:
            s2 = self._session2.snapshot()
            self._snap2 = s2
            for k, q, hit in s2["judged"]:
                self.noteJudged.emit(k, q, hit, 1)
            off = [n for n, x in ((self._singer, self._session), (self._singer2, self._session2)) if not x.heard]
            if self._player.silent2_for() > SOUND_GONE_S:
                self._mic_warning = f"O microfone de {self._singer2} desligou. Ligue de novo, pause e continue."
            elif self._time > self.firstNoteStart + MIC_WAIT_S:
                self._mic_warning = f"Não ouço o microfone de {' e '.join(off)}. Veja se está ligado." if off else ""
        self.frameChanged.emit()
        if self._state == "playing":
            if self._player.finished.is_set():
                self._finish()
            else:
                self._watch_sound()

    def _watch_sound(self) -> None:
        """Som que para no meio (cabo solto, TV desligada): sem isto a tela congelava em
        "tocando", sem explicar nada. Confere duas vezes, porque um engasgo do
        computador inteiro tambem atrasa o sinal da placa."""
        now = time.perf_counter()
        if self._player.silent_for() < SOUND_GONE_S:
            self._gone_at = 0.0
        elif not self._gone_at:
            self._gone_at = now
        elif now - self._gone_at > 0.25:
            self._gone_at = 0.0
            self._player.pause()
            self._set_state("paused", lost=SOUND_LOST)

    # ---- musica (muda so no carregamento) -----------------------------------

    @Property(str, notify=songChanged)
    def title(self) -> str:
        # o nome da biblioteca manda: com o da letra na frente, musica renomeada
        # continuava com o nome antigo na TV (22/12/2026)
        if self._pkg and not self._pkg.named:
            return (self._pkg.lyrics or {}).get("source", {}).get("title") or self._pkg.title
        return self._pkg.title if self._pkg else ""

    @Property(str, notify=songChanged)
    def artist(self) -> str:
        if self._pkg and not self._pkg.named:
            return (self._pkg.lyrics or {}).get("source", {}).get("artist") or self._pkg.artist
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

    @Property("QVariantList", notify=songChanged)
    def cues(self) -> list:
        """Voltas depois de trecho longo sem canto (solo): [{from, to}], to = a
        proxima nota. A tela mostra a deixa nos ultimos segundos antes de to."""
        return solo_cues(self._pkg.notes) if self._pkg else []

    @Property(bool, notify=songChanged)
    def hasLyrics(self) -> bool:
        return bool(self._pkg and self._pkg.lyrics and self._pkg.lyrics.get("lines"))

    @Property("QVariantList", notify=songChanged)
    def lyricLines(self) -> list:
        """[{start, ok, words: [{t, w}]}], uma vez por musica."""
        if not self.hasLyrics:
            return []
        cache = getattr(self, "_lines_cache", None)
        if cache and cache[0] is self._pkg:
            return cache[1]
        ref = self._pkg.reference
        out = add_pieces(display_lines(self._pkg.lyrics["lines"]), ref.midi, float(ref.hop))
        self._lines_cache = (self._pkg, out)
        return out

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

    @Property(str, notify=frameChanged)
    def micWarning(self) -> str:
        """Dupla: um dos microfones nao trouxe som nenhum, ou sumiu. "" = tudo certo."""
        return self._mic_warning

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
