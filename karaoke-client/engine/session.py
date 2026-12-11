"""Uma performance: analise ao vivo durante a musica e nota final no fim.

Thread propria, a 100 Hz. A tela le snapshot() uma vez por quadro de video.

Duas notas diferentes, de proposito:
  - AO VIVO: estimativa simples por nota, para dar retorno enquanto se canta
    (combo, brilho, numero que sobe). Nao e a nota oficial.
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
from scoring import (DEFAULT_DIFFICULTY, PitchTrack, ScoringConfig, config_for,
                     score_performance, speaker_bleed_pitch,
                     speaker_bleed_ratio)

from .package import SongPackage
from .realtime import CONF_MIN, window_for

TRAIL_S = 0.8              # rastro do indicador (FRONTEND.md 7.2)
BLEED_LIMIT = 0.6          # mesmo limite do sing.py
# Vazamento pela nota (scoring.speaker_bleed_pitch). Medido em 10/12/2026:
# voz original 0,075, cantarolando nas pausas 0,015; tentativa real com a
# caixa vazando 0,243, voz + caixa a 10% 0,296. O limite fica entre os grupos.
BLEED_PITCH_LIMIT = 0.15
WATCH_MIN_FRAMES = 300     # 3 s de "voz" em trecho sem vocal antes de avisar


class BleedWatch:
    """Versao ao vivo do speaker_bleed_pitch, barata por quadro: so contadores.

    Nos trechos sem vocal, conta quadros em que o microfone esta na mesma nota
    que o instrumental (qualquer oitava, atraso de ate 60 ms) e o mesmo contra
    o instrumental deslocado 3 e 5 s (o acaso). Serve para AVISAR durante a
    musica; a decisao de recusar e da nota final, com a funcao completa."""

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
MIN_COVERAGE = 0.4         # fracao da nota com voz para contar como tentada


def fold(d_semitones: float) -> float:
    """Desvio reduzido a mesma oitava: o scoring perdoa oitava, a tela tambem."""
    return d_semitones - 12.0 * round(d_semitones / 12.0)


class _NoteAcc:
    __slots__ = ("frames", "voiced", "devs", "in_tune_s")

    def __init__(self) -> None:
        self.frames = 0
        self.voiced = 0
        self.devs: list[float] = []
        self.in_tune_s = 0.0


class PerformSession:
    def __init__(self, pkg: SongPackage, player, comp_s: float, rms_gate: float | None,
                 save: bool = True, source: "queue.Queue | None" = None, tag: str = "",
                 difficulty: str = DEFAULT_DIFFICULTY) -> None:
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
        self.detector = yin.StreamingPitch(
            sr=self.sr, window=window_for(self.sr), hop=player.hop,
            rms_gate=rms_gate if rms_gate is not None else yin.RMS_GATE,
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
        self._q_num = 0.0
        self._q_den = 0.0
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
        self._last_ref = math.nan
        self._watch = BleedWatch(pkg.playback_midi)

    # ---- controle ---------------------------------------------------------

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1.0)

    # ---- leitura pela tela ------------------------------------------------

    def snapshot(self) -> dict:
        with self._lock:
            judged, self._judged = self._judged, []
            return {
                "disp": self._disp,
                "cents": self._cents,
                "curNote": self._cur_note,
                "streak": self._streak,
                "live": 100.0 * self._q_num / self._q_den if self._q_den else 0.0,
                "combo": self._combo,
                "judged": judged,
                "trail": list(self._trail),
                "bleedWarn": self._watch.warn,
            }

    # ---- thread -----------------------------------------------------------

    def _run(self) -> None:
        q = self.queue
        while not self._stop.is_set():
            try:
                block = q.get(timeout=0.05)
            except queue.Empty:
                continue
            self.detector.push(block)
            while True:
                try:
                    self.detector.push(q.get_nowait())
                except queue.Empty:
                    break
            frames = self.detector.poll()
            with self._lock:
                for t, f0, conf, rms in frames:
                    self._frame(t, f0, conf)

    def drain(self) -> None:
        """Chamado no fim: processa o que sobrou na fila, na thread chamadora."""
        self.stop()
        q = self.queue
        while True:
            try:
                self.detector.push(q.get_nowait())
            except queue.Empty:
                break
        with self._lock:
            for t, f0, conf, rms in self.detector.poll():
                self._frame(t, f0, conf)
            while self._p < len(self._acc):
                self._judge(self._p)
                self._p += 1

    def _frame(self, t: float, f0: float, conf: float) -> None:
        ts = t - self.comp_s                 # instante da musica deste quadro
        user = 69.0 + 12.0 * math.log2(f0 / 440.0) if f0 > 0 and conf >= CONF_MIN else math.nan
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
            disp = anchor + fold(shown - anchor)

        if in_note:
            acc = self._acc[k]
            acc.frames += 1
            if not math.isnan(user):
                acc.voiced += 1
                acc.devs.append(cents)
            if not math.isnan(user) and abs(cents) <= 25:
                self._streak += self.hop_s
            else:
                self._streak = 0.0
        else:
            self._streak = 0.0

        shown_cents = (disp - anchor) * 100.0 if not (math.isnan(disp) or math.isnan(anchor)) else 0.0
        self._t, self._disp, self._cents = ts, disp, shown_cents
        self._trail.append((ts, disp))

    def _judge(self, k: int) -> None:
        acc = self._acc[k]
        n = self.pkg.notes[k]
        cov = acc.voiced / acc.frames if acc.frames else 0.0
        if cov >= MIN_COVERAGE and acc.devs:
            c = float(np.median(acc.devs))
            q = cov * math.exp(-((c / self.cfg.pitch_sigma_cents) ** 2))
            hit = abs(c) <= self.cfg.pitch_sigma_cents
        else:
            q, hit = 0.0, False
        self._q_num += q * n.duration
        self._q_den += n.duration
        if hit:
            self._hits += 1
            self._combo += 1
            self._best_combo = max(self._best_combo, self._combo)
        else:
            self._combo = 0
        self._judged.append((k, q, hit))
        self._acc[k] = None  # libera memoria; ja julgada

    # ---- nota final -------------------------------------------------------

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        return self.detector.to_arrays(conf_min=CONF_MIN)

    def final(self, arrays: tuple[np.ndarray, np.ndarray] | None = None) -> dict:
        """score_performance sobre a trilha inteira. Chamar depois de drain().
        arrays: trilha ja filtrada (dupla: sem a voz do colega)."""
        midi, rms = arrays if arrays is not None else self.arrays()
        if not len(midi):
            raise RuntimeError("nenhum quadro de microfone capturado")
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
            "rejected": bool(reasons),
            "reject_reasons": reasons,
            "bleed_pitch": pitch_bleed,
            "bleed_warned": self._watch.warn,
            "live_estimate": round(100.0 * self._q_num / self._q_den, 1) if self._q_den else 0.0,
            "best_combo": self._best_combo,
            "notes_hit": self._hits,
            "latency_comp_ms": round(self.comp_s * 1000, 1),
            "overflows": self.player.overflows,
            "client": "karaoke-client",
            "difficulty": self.difficulty,
            # contorno cantado na grade da referencia (t = i*hop - comp), para
            # diagnostico e recalculo quando os pesos forem calibrados
            "user_hop": self.hop_s,
            "user_t0": -self.comp_s,
            "user_midi": [None if np.isnan(v) else round(float(v), 2) for v in midi],
            "user_rms": [round(float(v), 5) for v in rms],
        })
        if self.save:
            path = self.pkg.path / f"performance_{int(time.time())}{self.tag}.json"
            path.write_text(json.dumps(out, indent=1), encoding="utf-8")
            out["saved_to"] = str(path)
        return out


# ---- dupla --------------------------------------------------------------------

CROSSTALK_DB = 12.0      # a voz do colega chega ao meu microfone bem mais baixa
CROSSTALK_ST = 0.5       # e na mesma nota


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

