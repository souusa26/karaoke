"""Uma performance: analise ao vivo durante a musica e nota final no fim.

Thread propria, a 100 Hz. A tela le snapshot() uma vez por quadro de video.

Duas notas diferentes, de proposito:
  - AO VIVO: a nota ate aqui, pela mesma conta do fim (scoring.combine), mais o
    retorno de cada nota (combo, brilho). Ate 23/12/2026 era outra conta: quem
    terminava com 81 passava a musica vendo 47. Nao e a nota oficial.
  - FINAL: score_performance do scoring.py, o mesmo codigo do servidor, sobre
    a trilha inteira. E esta que vale e que vai para o arquivo.
"""

from __future__ import annotations

import json
import math
import queue
import threading
import time
from collections import deque
from pathlib import Path

import numpy as np

from . import paths  # noqa: F401
from .smooth import PitchSmoother
import yin
from scoring import (DEFAULT_DIFFICULTY, PitchTrack, ScoringConfig, combine,
                     config_for, detect_onsets, score_performance,
                     speaker_bleed_pitch, speaker_bleed_ratio)

from .package import SongPackage
from .realtime import CONF_MIN, window_for
from .unmix import Unmixer

TRAIL_S = 0.8              # rastro do indicador (FRONTEND.md 7.2)
TRAIL_CUT = 3.0            # semitons: salto maior que este corta o rastro, sem risco vertical
OCTAVE_SLACK = 1.5         # semitons alem de meia oitava antes de a tela trocar de oitava
# Nota ao vivo: a dinamica so se sabe no fim, e o ritmo precisa de alguns
# ataques. Ate la valem os numeros tipicos de quem canta em festa, tirados das
# cantorias gravadas (so com eles, sem medir o ritmo, as 10 do Muito facil ja
# ficavam a no maximo 1,1 ponto da nota do fim, 23/12/2026).
TYPICAL_ONSET_S = 0.25     # quanto o ataque costuma fugir do original
TYPICAL_ONSETS = 4         # quantos ataques medidos valem o mesmo que o tipico
TYPICAL_DYNAMICS = 0.2
BLEED_LIMIT = 0.6          # mesmo limite do sing.py
# Vazamento pela nota (scoring.speaker_bleed_pitch). Medido em 10/12/2026:
# voz original 0,075, cantarolando nas pausas 0,015; tentativa real com a
# caixa vazando 0,243, voz + caixa a 10% 0,296. O limite fica entre os grupos.
BLEED_PITCH_LIMIT = 0.15
WATCH_MIN_FRAMES = 300     # 3 s de "voz" em trecho sem vocal antes de avisar
# Microfone mudo (desligado, sem pilha, cabo solto): nem o barulho da sala chega. Um
# ligado passa de -70 dB ate em sala quieta; um estalo so nao conta como som.
MUTE_RMS, HEARD_FRAMES = 3e-4, 10
CATCH_UP = 50              # blocos de 10 ms lidos de uma vez, no maximo


class BleedWatch:
    """Versao ao vivo do speaker_bleed_pitch, barata por quadro: so contadores.

    Nos trechos sem vocal, conta quadros em que o microfone esta na mesma nota
    que o instrumental (qualquer oitava, atraso de ate 60 ms) e o mesmo contra
    o instrumental deslocado 3 e 5 s (o acaso). Serve para AVISAR durante a
    musica; quem decide marcar a nota e o fim, com a funcao completa."""

    LAGS = range(-6, 2)
    CONTROLS = (300, -500)

    def __init__(self, playback_midi: np.ndarray | None) -> None:
        self.pb = playback_midi
        self.n = self.hit = 0
        self.ctrl_n = self.ctrl_hit = 0

    def _match(self, user: float, j: int) -> bool | None:
        pb = self.pb
        seen = False
        for lag in self.LAGS:
            k = j + lag
            if 0 <= k < len(pb) and not math.isnan(pb[k]):
                seen = True
                if abs((user - pb[k] + 6.0) % 12.0 - 6.0) < 0.5:
                    return True
        return False if seen else None

    def feed(self, j: int, user: float) -> None:
        if self.pb is None or math.isnan(user):
            return
        m = self._match(user, j)
        if m is not None:
            self.n += 1
            self.hit += m
        for c in self.CONTROLS:
            m = self._match(user, j + c)
            if m is not None:
                self.ctrl_n += 1
                self.ctrl_hit += m

    @property
    def excess(self) -> float:
        if self.n < 50 or self.ctrl_n < 50:
            return 0.0
        chance = self.ctrl_hit / self.ctrl_n
        return max(0.0, (self.hit / self.n - chance) / max(1e-6, 1.0 - chance))

    @property
    def warn(self) -> bool:
        return self.n >= WATCH_MIN_FRAMES and self.excess >= BLEED_PITCH_LIMIT
MIN_COVERAGE = 0.4         # padrao; o nivel escolhido manda (ScoringConfig.live_min_coverage)


def fold(d_semitones: float) -> float:
    """Desvio reduzido a mesma oitava: o scoring perdoa oitava, a tela tambem."""
    return d_semitones - 12.0 * round(d_semitones / 12.0)


class _NoteAcc:
    __slots__ = ("frames", "voiced", "devs", "midi", "attack", "in_tune_s")

    def __init__(self) -> None:
        self.frames = 0
        self.voiced = 0
        self.devs: list[float] = []
        self.midi: list[float] = []      # altura crua, como a nota do fim a le
        self.attack = 0                  # quantas delas sao do ataque
        self.in_tune_s = 0.0


class PerformSession:
    def __init__(self, pkg: SongPackage, player, comp_s: float, rms_gate: float | None,
                 save: bool = True, source: "queue.Queue | None" = None, tag: str = "",
                 difficulty: str = DEFAULT_DIFFICULTY, unmix: bool = False) -> None:
        self.pkg = pkg
        self.queue = source if source is not None else player.queue   # microfone desta pessoa
        self.tag = tag              # sufixo do arquivo salvo (dupla: "-2")
        self.save = save            # demonstracao nao grava performance no pacote
        self.player = player
        self.comp_s = comp_s
        self.sr = player.samplerate
        self.hop_s = player.hop / self.sr
        if abs(self.hop_s - pkg.reference.hop) > 1e-9:
            raise ValueError(f"grade do cliente ({self.hop_s}s) difere da referencia ({pkg.reference.hop}s)")
        self.difficulty = difficulty
        self.cfg = config_for(difficulty)     # tolerancias do nivel escolhido
        # O microfone ouve a caixa de som: a musica e descontada antes de medir a voz, que
        # sai de la com volume proprio, entao o limiar aferido para o microfone nao vale
        self.room = Unmixer(self.sr, player.hop, comp_s, player.duration, rms_gate) if unmix else None
        self.detector = yin.StreamingPitch(
            sr=self.sr, window=window_for(self.sr), hop=player.hop,
            rms_gate=rms_gate if rms_gate is not None and not unmix else yin.RMS_GATE,
        )

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="performance", daemon=True)

        notes = pkg.notes
        self._starts = np.array([n.start for n in notes])
        self._ends = np.array([n.end for n in notes])
        self._p = 0                         # proxima nota a julgar
        self._acc = [_NoteAcc() for _ in notes]
        self._judged: list[tuple[int, float, bool]] = []   # fila para a tela
        self._live = 0.0                    # nota ate aqui, 0 a 100
        self._sung = 0                      # notas cantadas e, pesadas pela duracao,
        self._sung_s = self._pitch_s = self._stab_s = 0.0      # afinacao e estabilidade
        on = detect_onsets(pkg.reference, self.cfg)            # ritmo: so onde o original ataca
        self._attacks = [bool(on.size) and float(np.min(np.abs(on - n.start))) <= self.cfg.onset_match for n in notes]
        self._onsets: deque = deque(maxlen=32)                 # ultimos ataques de quem canta
        self._late: list[float] = []                           # quanto cada um fugiu do original
        self._quiet = 1 << 30                                  # quadros sem voz ate agora
        self._combo = 0
        self._best_combo = 0
        self._hits = 0

        self._t = 0.0
        self._disp = math.nan
        self._cents = 0.0
        self._cur_note = -1
        self._streak = 0.0
        self._trail: deque = deque(maxlen=int(TRAIL_S / self.hop_s))
        self._smooth = PitchSmoother()      # so a linha da tela (engine/smooth.py)
        self._oct = 0.0                     # oitavas entre a voz e o lugar dela na tela
        self._last_ref = math.nan
        self._watch = BleedWatch(pkg.playback_midi)
        self._loud = 0                      # quadros com algum som, qualquer som

    # ---- controle ---------------------------------------------------------

    def start(self) -> None:
        self._thread.start()

    @property
    def started(self) -> bool:
        return self._thread.ident is not None

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1.0)

    # ---- leitura pela tela ------------------------------------------------

    @property
    def heard(self) -> bool:
        """O microfone ja trouxe algum som, mesmo que nao seja canto?"""
        return self._loud >= HEARD_FRAMES

    def snapshot(self) -> dict:
        with self._lock:
            judged, self._judged = self._judged, []
            return {
                "disp": self._disp,
                "cents": self._cents,
                "curNote": self._cur_note,
                "streak": self._streak,
                "live": self._live,
                "combo": self._combo,
                "judged": judged,
                "trail": list(self._trail),
                # ouvindo a caixa de proposito, o aviso de que ouve a caixa so atrapalha
                "bleedWarn": self._watch.warn and self.room is None,
            }

    # ---- thread -----------------------------------------------------------

    def _push(self, block: np.ndarray) -> None:
        if self.room is not None:
            # som no microfone e o que ele ouviu, nao o que sobrou depois do desconto
            self._loud += float(np.sqrt(np.mean(block[:, 0] ** 2))) > MUTE_RMS
            try:
                block = self.room.push(block)
            except Exception:                    # a tela segue com o microfone cru
                block = block[:, 0]
        self.detector.push(block)

    def _poll(self) -> None:
        frames = self.detector.poll()
        with self._lock:
            for t, f0, conf, rms in frames:
                self._loud += self.room is None and rms > MUTE_RMS
                self._frame(t, f0, conf)

    def _run(self) -> None:
        q = self.queue
        while not self._stop.is_set():
            try:
                block = q.get(timeout=0.05)
            except queue.Empty:
                continue
            self._push(block)
            for _ in range(CATCH_UP):            # atrasou: recupera, mas sem deixar a tela esperando
                try:
                    self._push(q.get_nowait())
                except queue.Empty:
                    break
            self._poll()

    def drain(self) -> None:
        """Chamado no fim: processa o que sobrou na fila, na thread chamadora."""
        self.stop()
        self._thread.join(timeout=20.0)          # computador lento: duas contas juntas perderiam notas
        q = self.queue
        while True:
            try:
                self._push(q.get_nowait())
            except queue.Empty:
                break
        if self.room is not None:
            try:
                self.detector.push(self.room.flush())
            except Exception:
                pass
        self._poll()
        with self._lock:
            while self._p < len(self._acc):
                self._judge(self._p)
                self._p += 1

    def _frame(self, t: float, f0: float, conf: float) -> None:
        ts = t - self.comp_s                 # instante da musica deste quadro
        user = 69.0 + 12.0 * math.log2(f0 / 440.0) if f0 > 0 and conf >= CONF_MIN else math.nan
        if math.isnan(user):
            self._quiet += 1
        else:
            if self._quiet * self.hop_s >= self.cfg.onset_silence - 1e-9:
                self._onsets.append(ts)
            self._quiet = 0
        fx = getattr(self.player, "fx2" if self.tag else "fx", None)
        if fx is not None:
            fx.midi = user                    # o afinador do retorno segue esta voz
        ref = self.pkg.reference
        j = int(round(ts / ref.hop))
        r = ref.midi[j] if 0 <= j < len(ref.midi) else math.nan
        if not math.isnan(r):
            self._last_ref = r
        elif 0 <= j < len(ref.midi):
            self._watch.feed(j, user)     # trecho sem vocal: so a caixa deveria soar

        # julga as notas que ja terminaram
        while self._p < len(self._acc) and self._ends[self._p] < ts:
            self._judge(self._p)
            self._p += 1

        # nota em curso
        k = self._p
        in_note = k < len(self._acc) and self._starts[k] <= ts
        self._cur_note = k if in_note else -1

        anchor = self.pkg.notes[k].midi if in_note else (r if not math.isnan(r) else self._last_ref)
        if math.isnan(user):
            cents = 0.0
        elif math.isnan(anchor):
            cents = 0.0
        else:
            cents = fold(user - anchor) * 100.0          # a nota usa o valor cru
        shown = self._smooth.feed(user)                  # a tela usa o suavizado
        if math.isnan(shown):
            disp = math.nan
        elif math.isnan(anchor):
            disp = shown
        else:
            # so troca de oitava com folga: quem canta a meia oitava da nota
            # fazia a linha pular de cima para baixo a cada quadro
            if abs(shown - anchor - self._oct) > 6.0 + OCTAVE_SLACK:
                self._oct = 12.0 * round((shown - anchor) / 12.0)
            disp = shown - self._oct

        if in_note:
            acc = self._acc[k]
            acc.frames += 1
            if not math.isnan(user):
                acc.voiced += 1
                acc.devs.append(cents)
                acc.midi.append(user)
                acc.attack += acc.frames * self.hop_s <= self.cfg.onset_skip + 1e-9
            if not math.isnan(user) and abs(cents) <= 25:
                self._streak += self.hop_s
            else:
                self._streak = 0.0
        else:
            self._streak = 0.0

        shown_cents = (disp - anchor) * 100.0 if not (math.isnan(disp) or math.isnan(anchor)) else 0.0
        if abs(disp - self._disp) > TRAIL_CUT:
            self._trail.append((ts, math.nan))           # corta a linha no salto
        self._t, self._disp, self._cents = ts, disp, shown_cents
        self._trail.append((ts, disp))

    def _judge(self, k: int) -> None:
        acc = self._acc[k]
        n = self.pkg.notes[k]
        cov = acc.voiced / acc.frames if acc.frames else 0.0
        if cov >= self.cfg.live_min_coverage and acc.devs:
            c = float(np.median(acc.devs))
            q = cov * math.exp(-((c / self.cfg.pitch_sigma_cents) ** 2))
            hit = abs(c) <= self.cfg.pitch_sigma_cents
        else:
            q, hit = 0.0, False
        self._add_live(k, n, cov, acc)
        if hit:
            self._hits += 1
            self._combo += 1
            self._best_combo = max(self._best_combo, self._combo)
        else:
            self._combo = 0
        self._judged.append((k, q, hit))
        self._acc[k] = None  # libera memoria; ja julgada

    def _add_live(self, k: int, n, cov: float, acc: _NoteAcc) -> None:
        """Soma a nota k na nota ao vivo, com as regras de score_performance."""
        if acc.midi and cov >= self.cfg.min_coverage_frac:
            core = acc.midi[acc.attack:]
            if len(core) < 2:
                core = acc.midi
            p = fold(float(np.median(core)) - n.midi) * 100.0 / self.cfg.pitch_sigma_cents
            s = float(np.std(core)) * 100.0 / self.cfg.stability_sigma_cents
            self._sung += 1
            self._sung_s += n.duration
            self._pitch_s += n.duration * math.exp(-p * p)
            self._stab_s += n.duration * math.exp(-s * s)
            late = min((o - self._starts[k] for o in self._onsets), key=abs, default=math.inf)
            if self._attacks[k] and abs(late) <= self.cfg.onset_search:
                self._late.append(late)
        if self._sung:
            self._live = combine(self.cfg, self._pitch_s / self._sung_s, self._timing(),
                                 self._stab_s / self._sung_s, TYPICAL_DYNAMICS, self._sung / (k + 1))

    def _timing(self) -> float:
        """Ritmo ate aqui (0 a 1). Atraso igual em tudo e do som, nao de quem
        canta: sai pela mediana, como o fim faz com estimate_time_offset."""
        sigma = self.cfg.timing_sigma_s
        typical = sigma / math.hypot(sigma, TYPICAL_ONSET_S)
        if not self._late:
            return typical
        d = (np.array(self._late) - np.median(self._late)) / sigma
        return (TYPICAL_ONSETS * typical + float(np.exp(-d * d).sum())) / (TYPICAL_ONSETS + len(d))

    # ---- nota final -------------------------------------------------------

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        if self.room is not None:
            try:
                return self.room.arrays()        # a musica inteira, melhor que a conta ao vivo
            except Exception as e:               # nunca tira a nota de quem cantou
                self.room.report = {"found": False, "error": type(e).__name__}
        return self.detector.to_arrays(conf_min=CONF_MIN)

    def final(self, arrays: tuple[np.ndarray, np.ndarray] | None = None) -> dict:
        """score_performance sobre a trilha inteira. Chamar depois de drain().
        arrays: trilha ja filtrada (dupla: sem a voz do colega)."""
        midi, rms = arrays if arrays is not None else self.arrays()
        if not len(midi):
            raise NoSound("nenhum quadro de microfone capturado")
        user = PitchTrack(self.hop_s, midi, rms, t0=-self.comp_s)
        result = score_performance(self.pkg.notes, self.pkg.reference, user, self.cfg)
        bleed = float(speaker_bleed_ratio(rms, self.pkg.playback_env, self.pkg.reference.voiced()))
        # pela nota: microfone na grade da referencia (quadro i = i*hop - comp)
        pitch_bleed = {"excess": 0.0}
        if self.pkg.playback_midi is not None:
            shift = int(round(self.comp_s / self.hop_s))
            n_ref = len(self.pkg.reference.midi)
            mic = np.full(n_ref, np.nan)
            part = midi[shift: shift + n_ref]
            mic[: len(part)] = part
            pitch_bleed = speaker_bleed_pitch(mic, self.pkg.playback_midi,
                                              self.pkg.reference.voiced(), self.hop_s)
        reasons = []
        if bleed > BLEED_LIMIT:
            reasons.append("volume do microfone acompanha a caixa")
        if pitch_bleed["excess"] >= BLEED_PITCH_LIMIT:
            reasons.append("microfone na mesma nota da caixa nos trechos sem canto")

        out = result.to_dict()
        out.update({
            "bleed": round(bleed, 3),
            # O microfone ouviu a caixa: a nota vale e leva uma marca no ranking.
            # Ate 22/12/2026 ela era recusada; numa festa com caixa de som isso
            # tirou do ranking uma cantoria com 99% da letra e nota 87
            "heard_speaker": bool(reasons),
            "speaker_reasons": reasons,
            "bleed_pitch": pitch_bleed,
            "bleed_warned": self._watch.warn,
            "live_estimate": round(self._live, 1),
            "best_combo": self._best_combo,
            "notes_hit": self._hits,
            "latency_comp_ms": round(self.comp_s * 1000, 1),
            "overflows": self.player.overflows,
            "client": "karaoke-client",
            "difficulty": self.difficulty,
            "transpose": int(getattr(self.pkg, "semitones", 0)),
            # contorno cantado na grade da referencia (t = i*hop - comp), para
            # diagnostico e recalculo quando os pesos forem calibrados
            "user_hop": self.hop_s,
            "user_t0": -self.comp_s,
            "user_midi": [None if np.isnan(v) else round(float(v), 2) for v in midi],
            "user_rms": [round(float(v), 5) for v in rms],
            **({"room": self.room.report} if self.room is not None else {}),
        })
        if self.save:
            path = self.pkg.path / f"performance_{int(time.time())}{self.tag}.json"
            path.write_text(json.dumps(out, indent=1), encoding="utf-8")
            out["saved_to"] = str(path)
        return out

    def silent(self) -> dict:
        """No lugar de final() quando o microfone nao trouxe som nenhum: nao ha nota
        a dar, e zero no ranking seria culpa do aparelho."""
        return {"silent": True, "total": 0.0, "pitch": 0.0, "timing": 0.0, "stability": 0.0, "dynamics": 0.0,
                "coverage": 0.0, "worst": [], "heard_speaker": False, "difficulty": self.difficulty}


class NoSound(RuntimeError):
    """Nenhum microfone trouxe som: nao da para calcular a nota."""


# ---- dupla --------------------------------------------------------------------

CROSSTALK_DB = 12.0      # a voz do colega chega ao meu microfone bem mais baixa
CROSSTALK_ST = 0.5       # e na mesma nota


def duet_scores(s1: PerformSession, s2: PerformSession) -> tuple[dict, dict, dict]:
    """As duas notas (depois de drain()) e o que saiu como eco do colega. Microfone
    mudo nao tira a nota da outra pessoa: ate 23/12/2026 a dupla inteira acabava em
    "algo deu errado", com uma delas em 87."""
    if not (s1.heard or s2.heard):
        raise NoSound("nenhum som nos dois microfones")
    a, b, info = drop_crosstalk(s1.arrays(), s1.comp_s, s2.arrays(), s2.comp_s, s1.hop_s)
    return s1.final(a) if s1.heard else s1.silent(), s2.final(b) if s2.heard else s2.silent(), info


def drop_crosstalk(a: tuple[np.ndarray, np.ndarray], comp_a: float,
                   b: tuple[np.ndarray, np.ndarray], comp_b: float,
                   hop: float) -> tuple[tuple[np.ndarray, np.ndarray], tuple[np.ndarray, np.ndarray], dict]:
    """Dois microfones na mesma sala: cada um tambem capta o colega, mais
    baixo. Num mesmo instante da musica, se os dois tem voz na mesma nota e
    um esta CROSSTALK_DB abaixo do outro, o mais baixo e so eco do colega e
    perde aquele quadro. Cantar junto em unissono, cada um no seu microfone,
    deixa os dois com volume parecido e nao e cortado.

    Quadro i de cada trilha = instante i*hop - comp. Devolve as trilhas
    filtradas e quantos quadros cada uma perdeu."""
    ma, ra = a[0].copy(), a[1]
    mb, rb = b[0].copy(), b[1]
    d = int(round((comp_b - comp_a) / hop))        # quadro de b no mesmo instante de a: i + d
    ia = np.arange(len(ma))
    ib = ia + d
    ok = (ib >= 0) & (ib < len(mb))
    ia, ib = ia[ok], ib[ok]
    both = ~np.isnan(ma[ia]) & ~np.isnan(mb[ib]) & (np.abs(ma[ia] - mb[ib]) <= CROSSTALK_ST)
    ratio_db = 20 * np.log10(np.maximum(ra[ia], 1e-9) / np.maximum(rb[ib], 1e-9))
    a_echo = both & (ratio_db <= -CROSSTALK_DB)
    b_echo = both & (ratio_db >= CROSSTALK_DB)
    ma[ia[a_echo]] = np.nan
    mb[ib[b_echo]] = np.nan
    return (ma, ra), (mb, rb), {"dropped_1": int(a_echo.sum()), "dropped_2": int(b_echo.sum())}

