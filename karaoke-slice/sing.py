"""
sing.py - Toca o instrumental, captura o microfone e pontua.

E a fatia vertical: valida o scoring com voz de verdade, sem servidor, sem
banco, sem interface. Se a nota que sai daqui fizer sentido quando voce canta
certo e quando canta errado de proposito, o resto do projeto e construcao.

Uso:
    python sing.py ./preparado
    python sing.py ./preparado --guide 0.25      # com guia vocal
    python sing.py ./preparado --latency-ms 35   # ajuste fino manual
    python sing.py --list-devices

Use fone de ouvido. Com caixa de som, o microfone capta o proprio instrumental
e o detector passa a medir a musica em vez da sua voz.
"""

from __future__ import annotations

import argparse
import json
import queue
import sys
import threading
import time
from pathlib import Path

import numpy as np

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "shared"))  # scoring.py e yin.py

import yin
from scoring import (
    Note,
    PitchTrack,
    ScoringConfig,
    score_performance,
    speaker_bleed_ratio,
)

SR = 44100
BLOCK = 441          # 10 ms, casa com o hop da analise
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(midi: float) -> str:
    i = int(round(midi))
    return f"{NOTE_NAMES[i % 12]}{i // 12 - 1}"


def load_prepared(d: Path) -> tuple[np.ndarray, np.ndarray, PitchTrack, list[Note]]:
    import soundfile as sf

    inst, sr = sf.read(str(d / "instrumental.wav"), dtype="float32", always_2d=True)
    if sr != SR:
        sys.exit(f"instrumental esta a {sr} Hz, esperado {SR}")

    guide = np.zeros_like(inst)
    gp = d / "vocals.wav"
    if gp.exists():
        g, gsr = sf.read(str(gp), dtype="float32", always_2d=True)
        if gsr == SR:
            n = min(len(g), len(inst))
            guide[:n] = g[:n, :inst.shape[1]]

    ref = np.load(d / "reference.npz")
    track = PitchTrack(float(ref["hop"]), ref["midi"], ref["rms"])
    notes = [Note(**n) for n in json.loads((d / "notes.json").read_text())]
    return inst, guide, track, notes


def playback_envelope(inst: np.ndarray, hop_s: float, n: int) -> np.ndarray:
    """Energia do instrumental na grade da analise, para a checagem anti-fraude."""
    hop = int(round(hop_s * SR))
    mono = inst.mean(axis=1)
    out = np.zeros(n)
    for i in range(n):
        seg = mono[i * hop:(i + 1) * hop]
        if seg.size:
            out[i] = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Canta e pontua")
    ap.add_argument("prepared", nargs="?", type=Path)
    ap.add_argument("--guide", type=float, default=0.0, help="volume do guia vocal 0..1")
    ap.add_argument("--volume", type=float, default=0.8)
    ap.add_argument("--latency-ms", type=float, default=None,
                    help="compensacao manual; por padrao usa a reportada pelo driver")
    ap.add_argument("--in-device", default=None)
    ap.add_argument("--out-device", default=None)
    ap.add_argument("--conf", type=float, default=0.5, help="confianca minima do YIN")
    ap.add_argument("--list-devices", action="store_true")
    args = ap.parse_args()

    import sounddevice as sd

    if args.list_devices:
        print(sd.query_devices())
        return
    if not args.prepared:
        sys.exit("informe o diretorio preparado, ou use --list-devices")

    inst, guide, ref_track, notes = load_prepared(args.prepared)
    if not notes:
        sys.exit("notes.json vazio, a referencia nao tem notas")

    mix = inst * args.volume
    if args.guide > 0:
        mix = mix + guide * args.guide
    peak = float(np.max(np.abs(mix)))
    if peak > 1.0:
        mix = mix / peak

    detector = yin.StreamingPitch(sr=SR, window=yin.WINDOW, hop=yin.HOP)
    mic_q: queue.Queue[np.ndarray] = queue.Queue()
    pos = 0
    done = threading.Event()

    def callback(indata, outdata, frames, time_info, status):
        nonlocal pos
        if status:
            print(f"\n[audio] {status}", file=sys.stderr)
        end = pos + frames
        chunk = mix[pos:end]
        if len(chunk) < frames:
            outdata[:len(chunk)] = chunk
            outdata[len(chunk):] = 0
            done.set()
        else:
            outdata[:] = chunk
        pos = end
        # O callback roda em thread de tempo real: so copia e sai. Analisar
        # aqui dentro produz estouro de buffer e clique no audio.
        mic_q.put(indata[:, 0].copy())

    stream = sd.Stream(
        samplerate=SR, blocksize=BLOCK, dtype="float32", channels=(1, mix.shape[1]),
        device=(args.in_device, args.out_device), callback=callback,
    )

    print(f"musica: {len(mix) / SR:.1f}s   notas: {len(notes)}")
    with stream:
        lat_in, lat_out = stream.latency
        comp = (args.latency_ms / 1000.0) if args.latency_ms is not None else (lat_in + lat_out)
        print(f"latencia: entrada {lat_in*1000:.0f}ms + saida {lat_out*1000:.0f}ms "
              f"-> compensando {comp*1000:.0f}ms")
        print("cantando... (ctrl-c para abortar)\n")

        ref_times = ref_track.times()
        try:
            while not done.is_set() or not mic_q.empty():
                try:
                    block = mic_q.get(timeout=0.5)
                except queue.Empty:
                    continue
                detector.push(block)
                for t, f0, conf, rms in detector.poll():
                    if int(t * 100) % 10:
                        continue
                    j = int((t - comp) / ref_track.hop)
                    r = ref_track.midi[j] if 0 <= j < len(ref_times) else np.nan
                    sung = (69 + 12 * np.log2(f0 / 440)) if f0 > 0 and conf >= args.conf else np.nan
                    alvo = note_name(r) if not np.isnan(r) else "  -"
                    voce = note_name(sung) if not np.isnan(sung) else "  -"
                    dev = ""
                    if not np.isnan(r) and not np.isnan(sung):
                        c = (sung - r) * 100
                        c -= 1200 * round(c / 1200)
                        dev = f"{c:+6.0f}c"
                    print(f"\r{t:6.1f}s  alvo {alvo:>4}  voce {voce:>4} {dev:>8}",
                          end="", flush=True)
        except KeyboardInterrupt:
            print("\nabortado")

    print("\n")
    midi, rms = detector.to_arrays(conf_min=args.conf)
    if not len(midi):
        sys.exit("nenhum quadro capturado, confira o dispositivo de entrada")

    user = PitchTrack(yin.HOP / SR, midi, rms, t0=-comp)
    cfg = ScoringConfig()
    result = score_performance(notes, ref_track, user, cfg)

    print("=" * 46)
    print(result.summary())
    print("=" * 46)

    pb = playback_envelope(inst, ref_track.hop, len(ref_track.rms))
    bleed = speaker_bleed_ratio(rms, pb, ref_track.voiced())
    print(f"\nvazamento de caixa: {bleed:.2f}", end="")
    print("  <- alto demais, use fone" if bleed > 0.6 else "  ok")

    worst = sorted((e for e in result.per_note if e.get("cents") is not None),
                   key=lambda e: -abs(e["cents"]))[:5]
    if worst:
        print("\nnotas mais desafinadas:")
        for e in worst:
            print(f"  {e['start']:6.2f}s  {note_name(e['midi']):>4}  {e['cents']:+6.0f} cents")

    out = args.prepared / f"performance_{int(time.time())}.json"
    out.write_text(json.dumps(result.to_dict(), indent=1))
    print(f"\ndetalhe salvo em {out.name}")


if __name__ == "__main__":
    main()
