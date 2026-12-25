"""
test_slice.py - Validacao do scoring e do detector, sem microfone.

A pergunta que este script responde: o algoritmo reage do jeito certo a cada
tipo de erro de canto? Antes de ligar microfone, GPU e interface, isso precisa
estar de pe, porque e a unica parte do projeto que pode simplesmente nao
funcionar.

Imprime a tabela dos casos e confere cada um; sai com erro se algum falhar.
"""

from __future__ import annotations

import numpy as np

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "shared"))  # scoring.py e yin.py

import yin
from scoring import (
    Note,
    DIFFICULTIES,
    PitchTrack,
    ScoringConfig,
    config_for,
    hz_to_midi,
    midi_to_hz,
    score_performance,
    segment_notes,
    speaker_bleed_ratio,
)

HOP = 0.01
RNG = np.random.default_rng(42)
FAILS: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    print(f"  {'ok    ' if cond else 'FALHOU'} {label}  {detail}")
    if not cond:
        FAILS.append(label)


# --------------------------------------------------------------------------
# Geracao de referencia e de performances sinteticas
# --------------------------------------------------------------------------

MELODY = [
    # (midi, duracao, pausa depois)
    (67, 0.50, 0.05), (69, 0.50, 0.05), (71, 0.45, 0.10),
    (72, 0.80, 0.20), (71, 0.40, 0.05), (69, 0.40, 0.05),
    (67, 0.90, 0.30), (64, 0.50, 0.05), (65, 0.50, 0.05),
    (67, 1.00, 0.25), (69, 0.45, 0.05), (71, 0.45, 0.05),
    (72, 0.60, 0.15), (74, 0.55, 0.05), (72, 0.50, 0.10),
    (71, 1.20, 0.40),
]

# Frases com notas ligadas (pausa zero), como canta gente de verdade: nas 39
# musicas da biblioteca, 74% das notas comecam sem silencio antes.
TIED = [
    (67, 0.35, 0.0), (69, 0.30, 0.0), (71, 0.45, 0.40),
    (72, 0.40, 0.0), (71, 0.25, 0.0), (69, 0.30, 0.0), (67, 0.70, 0.20),
    (64, 0.30, 0.0), (67, 0.35, 0.0), (69, 0.80, 0.50),
    (72, 0.30, 0.0), (74, 0.30, 0.0), (72, 0.35, 0.0), (71, 0.90, 0.40),
]


def build_track(melody, *, transpose=0.0, jitter_cents=0.0, timing_jitter=0.0,
                global_delay=0.0, skip_prob=0.0, flat_dynamics=False,
                random_pitch=False, rng=RNG) -> tuple[PitchTrack, list[Note]]:
    """Monta um contorno quadro a quadro a partir de uma melodia."""
    events, t = [], global_delay
    for midi, dur, rest in melody:
        offset = rng.uniform(-timing_jitter, timing_jitter) if timing_jitter else 0.0
        events.append((t + offset, t + offset + dur, midi))
        t += dur + rest

    total = t + 0.5
    n = int(total / HOP)
    midi_arr = np.full(n, np.nan)
    rms_arr = np.zeros(n)
    notes: list[Note] = []

    for start, end, midi in events:
        if skip_prob and rng.random() < skip_prob:
            continue
        i0, i1 = int(start / HOP), int(end / HOP)
        i1 = min(i1, n)
        if i1 <= i0:
            continue
        k = i1 - i0

        if random_pitch:
            base = rng.uniform(60, 76)
        else:
            base = midi + transpose

        seg = np.full(k, float(base))
        if jitter_cents:
            seg = seg + rng.normal(0, jitter_cents / 100.0, k)

        midi_arr[i0:i1] = seg
        notes.append(Note(start, end, float(midi)))

        # Envelope: ataque rapido, sustentacao, queda.
        env = np.ones(k)
        a = max(1, int(0.04 / HOP))
        env[:a] = np.linspace(0.2, 1.0, a)
        if k > a:
            env[a:] = np.linspace(1.0, 0.55, k - a)
        rms_arr[i0:i1] = 0.12 * (np.ones(k) if flat_dynamics else env)

    return PitchTrack(HOP, midi_arr, rms_arr), notes


def run(label: str, user: PitchTrack, ref_notes, ref_track, cfg):
    r = score_performance(ref_notes, ref_track, user, cfg)
    print(
        f"{label:<26} {r.total:6.1f} | af {r.pitch:5.1f} "
        f"rit {r.timing:5.1f} est {r.stability:5.1f} din {r.dynamics:5.1f} "
        f"cob {r.coverage:5.1f} | 8va {r.octave_offset:+d} "
        f"off {r.time_offset*1000:+5.0f}ms"
    )
    return r


def main() -> int:
    cfg = ScoringConfig()

    ref_track, _ = build_track(MELODY)
    ref_notes = segment_notes(ref_track, cfg)

    print("=" * 78)
    print("SEGMENTACAO DA REFERENCIA")
    print("=" * 78)
    print(f"melodia com {len(MELODY)} notas -> {len(ref_notes)} notas segmentadas")
    mismatch = [
        (n.midi, m[0]) for n, m in zip(ref_notes, MELODY) if abs(n.midi - m[0]) > 0.01
    ]
    print(f"alturas divergentes da melodia original: {len(mismatch)}")
    durs = [n.duration for n in ref_notes]
    print(f"duracao min {min(durs):.2f}s  max {max(durs):.2f}s")

    print()
    print("=" * 78)
    print("PERFORMANCES SINTETICAS")
    print("=" * 78)
    print(f"{'caso':<26} {'TOTAL':>6} | dimensoes (0-100)")
    print("-" * 78)

    cases = [
        ("perfeita", dict()),
        ("oitava abaixo", dict(transpose=-12)),
        ("oitava acima", dict(transpose=+12)),
        ("25 cents de desvio", dict(transpose=0.25)),
        ("50 cents de desvio", dict(transpose=0.50)),
        ("meio tom acima", dict(transpose=1.0)),
        ("um tom acima", dict(transpose=2.0)),
        ("tremido leve", dict(jitter_cents=30)),
        ("tremido forte", dict(jitter_cents=120)),
        ("atraso fixo 150ms", dict(global_delay=0.150)),
        ("ritmo erratico", dict(timing_jitter=0.18)),
        ("pula 30% das notas", dict(skip_prob=0.30)),
        ("pula 70% das notas", dict(skip_prob=0.70)),
        ("sem dinamica", dict(flat_dynamics=True)),
        ("alturas aleatorias", dict(random_pitch=True)),
    ]

    got = {}
    for label, kwargs in cases:
        user, _ = build_track(MELODY, rng=np.random.default_rng(7), **kwargs)
        got[label] = run(label, user, ref_notes, ref_track, cfg)

    print()
    tot = {k: r.total for k, r in got.items()}
    order = ["perfeita", "tremido leve", "sem dinamica", "25 cents de desvio", "ritmo erratico",
             "50 cents de desvio", "pula 70% das notas", "meio tom acima", "alturas aleatorias", "um tom acima"]
    check("a nota cai na ordem certa, do acerto ao erro",
          all(tot[a] > tot[b] for a, b in zip(order, order[1:])), " > ".join(f"{tot[k]:.0f}" for k in order))
    check("cantar igual tira nota cheia, em qualquer oitava",
          min(tot["perfeita"], tot["oitava abaixo"], tot["oitava acima"]) > 98)
    check("atraso fixo do equipamento nao tira ponto", abs(tot["atraso fixo 150ms"] - tot["perfeita"]) < 1
          and abs(got["atraso fixo 150ms"].time_offset - 0.15) < 0.011)
    check("tremer pesa mais quanto mais se treme", tot["tremido leve"] > tot["tremido forte"] + 10)
    check("deixar de cantar pesa", tot["perfeita"] > tot["pula 30% das notas"] + 10 > tot["pula 70% das notas"] + 30)
    check("entrar fora do tempo aparece no ritmo", got["ritmo erratico"].timing < 85 < got["perfeita"].timing,
          f"{got['ritmo erratico'].timing:.0f} de {got['perfeita'].timing:.0f}")

    tied_ref, _ = build_track(TIED)
    tied_notes = segment_notes(tied_ref, cfg)
    same = score_performance(tied_notes, tied_ref, tied_ref, cfg)
    check("cantar igual ao original com notas ligadas tira o ritmo cheio (ate 22/12/2026 tirava a metade)",
          same.timing > 95 and same.notes_with_onset < len(tied_notes),
          f"ritmo {same.timing:.0f}, {same.notes_with_onset} de {len(tied_notes)} notas tem ataque")
    held = tied_ref.midi.copy()                      # emenda a pausa de 0,2 s sem respirar
    i = int(2.75 / HOP)
    held[i:i + 21] = held[i - 1]
    legato = score_performance(tied_notes, tied_ref, PitchTrack(HOP, held, tied_ref.rms), cfg)
    check("emendar uma pausa curta sem respirar nao zera o ritmo", legato.timing > 90, f"ritmo {legato.timing:.0f}")
    # a segunda e a terceira frase entram 0,15 e 0,30 s atrasadas; a ultima, na hora
    moved = {2: 0.55, 6: 0.35, 9: 0.20}
    late, _ = build_track([(m, d, moved.get(k, rest)) for k, (m, d, rest) in enumerate(TIED)])
    lt = score_performance(tied_notes, tied_ref, late, cfg)
    check("com notas ligadas, entrar fora do tempo continua aparecendo", lt.timing < same.timing - 15, f"ritmo {lt.timing:.0f}")

    amateur, _ = build_track(MELODY, rng=np.random.default_rng(7), transpose=0.4, jitter_cents=60, skip_prob=0.2)
    lv = [score_performance(segment_notes(ref_track), ref_track, amateur, config_for(k)).total for k in DIFFICULTIES]
    check("a mesma cantoria vale mais quanto mais facil o nivel", all(a < b for a, b in zip(lv, lv[1:])),
          " < ".join(f"{v:.0f}" for v in lv))

    print()
    print("=" * 78)
    print("ANTI-FRAUDE: microfone apontado para a caixa")
    print("=" * 78)
    # Playback = instrumental, com energia tambem onde nao ha vocal (intro,
    # solo, respiros). E justamente nesses trechos que a fraude se revela.
    vocal_mask = ref_track.voiced()
    playback = 0.09 + 0.03 * np.sin(np.arange(len(vocal_mask)) * 0.02)

    fraude = playback * 0.6 + RNG.normal(0, 0.002, len(playback))
    honest, _ = build_track(MELODY, rng=np.random.default_rng(3), jitter_cents=40)
    hr = np.zeros(len(playback))
    hr[: len(honest.rms)] = honest.rms[: len(playback)]

    cheat, fair = (speaker_bleed_ratio(x, playback, vocal_mask) for x in (fraude, hr))
    print(f"microfone captando o playback : {cheat:.3f}  <- alto")
    print(f"pessoa cantando de verdade    : {fair:.3f}  <- baixo")
    check("microfone na caixa de som e percebido, cantor de verdade nao", cheat > 0.8 and fair < 0.3)

    print()
    print("=" * 78)
    print("DETECTOR YIN: precisao em sinal sintetico")
    print("=" * 78)
    sr = yin.SR
    t = np.arange(yin.WINDOW) / sr
    print(f"{'nota':<8} {'alvo Hz':>9} {'detectado':>10} {'erro':>9} {'conf':>6}")
    print("-" * 78)
    worst = 0.0
    for midi in [43, 48, 55, 60, 62, 67, 72, 79]:
        f = float(midi_to_hz(midi))
        # Serrilhada com 8 harmonicos: mais parecido com voz que um seno puro.
        sig = sum(np.sin(2 * np.pi * f * k * t) / k for k in range(1, 9))
        sig = (sig / np.max(np.abs(sig))).astype(np.float32) * 0.3
        f0, conf, _ = yin.detect(sig, sr)
        cents = 1200 * np.log2(f0 / f) if f0 > 0 else float("nan")
        worst = max(worst, abs(cents))
        name = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"][midi % 12]
        print(f"{name}{midi//12-1:<7} {f:9.2f} {f0:10.2f} {cents:+8.1f}c {conf:6.2f}")
    print(f"\npior erro: {worst:.1f} cents")
    check("o detector acerta a altura", worst < 5, f"{worst:.1f} cents")

    print()
    print("=" * 78)
    print("DETECTOR YIN: silencio e ruido")
    print("=" * 78)
    sil = np.zeros(yin.WINDOW, dtype=np.float32)
    f0, conf, rms = yin.detect(sil, sr)
    print(f"silencio      -> f0 {f0:.1f} conf {conf:.2f} rms {rms:.5f}")
    noise = RNG.normal(0, 0.1, yin.WINDOW).astype(np.float32)
    n0, conf, rms = yin.detect(noise, sr)
    print(f"ruido branco  -> f0 {n0:.1f} conf {conf:.2f} rms {rms:.5f}")
    check("silencio e ruido nao viram nota", f0 == 0 and n0 == 0)

    print("\n" + (f"{len(FAILS)} falha(s): " + ", ".join(FAILS) if FAILS else "tudo passou"))
    return 1 if FAILS else 0


if __name__ == "__main__":
    _sys.exit(main())
