"""
prepare.py - Separa uma musica e extrai a referencia de altura.

Roda uma vez por musica, no servidor, com GPU e sem pressa. Produz tudo que o
runtime precisa para pontuar uma performance:

    <saida>/
        instrumental.wav   playback do karaoke
        vocals.wav         vocal isolado, vira guia e referencia
        reference.npz      contorno de F0 e envelope de energia
        notes.json         notas segmentadas
        meta.json          parametros usados nesta extracao
        lyrics.json        letra sincronizada por palavra (lyrics.py), se achar

Uso:
    python prepare.py musica.flac --out ./preparado
    python prepare.py musica.flac --out ./preparado --model htdemucs_ft --device cuda

Observacao sobre qualidade de fonte: o Demucs foi treinado em audio full band.
Alimentar com MP3 de bitrate baixo deixa residuo de voz audivel no instrumental,
que e exatamente o que estraga karaoke. Use a melhor fonte que tiver.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

import sys as _sys
from pathlib import Path as _Path
_sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "shared"))  # scoring.py e yin.py

import loudness
import yin
from scoring import PitchTrack, ScoringConfig, drop_weak_voice, hz_to_midi, segment_notes

HOP_S = 0.01
CREPE_SR = 16000
CREPE_HOP = int(CREPE_SR * HOP_S)      # 160 amostras = 10 ms


def run_demucs(src: Path, workdir: Path, model: str, device: str) -> tuple[Path, Path]:
    """
    Separa em vocal e acompanhamento.

    --two-stems=vocals pede os dois stems que interessam e evita gastar tempo
    separando bateria e baixo, que o karaoke nao usa.
    """
    workdir.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "demucs",
        "--two-stems=vocals",
        "-n", model,
        "-d", device,
        "-o", str(workdir),
        str(src),
    ]
    print(f"[demucs] {model} em {device}")
    subprocess.run(cmd, check=True)

    out = workdir / model / src.stem
    vocals, inst = out / "vocals.wav", out / "no_vocals.wav"
    if not vocals.exists() or not inst.exists():
        raise RuntimeError(f"demucs nao produziu os stems em {out}")
    return vocals, inst


def extract_reference(vocals: Path, device: str, model: str = "full") -> PitchTrack:
    """
    Contorno de F0 do vocal isolado, via CREPE.

    torchcrepe e nao crepe: o Demucs ja traz torch, entao usar a versao PyTorch
    evita arrastar TensorFlow so por causa disso.

    Isolar o vocal antes e o que torna isso viavel. Rodando sobre a mistura, o
    detector enxerga baixo e harmonia e devolve um contorno que nao corresponde
    a melodia que alguem vai cantar.
    """
    import torch
    import torchaudio
    import torchcrepe

    # soundfile em vez de torchaudio.load: torchaudio >= 2.9 exige torchcodec,
    # que no Windows depende das DLLs "shared" do ffmpeg.
    import soundfile as sf
    data, sr = sf.read(str(vocals), dtype="float32", always_2d=True)
    audio = torch.from_numpy(data.T.copy())
    audio = audio.mean(dim=0, keepdim=True)
    if sr != CREPE_SR:
        audio = torchaudio.functional.resample(audio, sr, CREPE_SR)

    print(f"[crepe] {audio.shape[1] / CREPE_SR:.1f}s em {device}")
    pitch, periodicity = torchcrepe.predict(
        audio,
        CREPE_SR,
        CREPE_HOP,
        fmin=50.0,
        fmax=1100.0,
        model=model,
        batch_size=512,
        device=device,
        return_periodicity=True,
    )

    # Mediana na periodicidade tira falsos positivos isolados, media na altura
    # tira o jitter. Os dois sao recomendados pelo proprio torchcrepe.
    periodicity = torchcrepe.filter.median(periodicity, 3)
    pitch = torchcrepe.filter.mean(pitch, 3)
    pitch = torchcrepe.threshold.At(0.21)(pitch, periodicity)

    f0 = pitch.squeeze(0).cpu().numpy()
    f0 = np.nan_to_num(f0, nan=0.0)
    midi = hz_to_midi(f0)

    # Envelope de energia na mesma grade, para a dimensao de dinamica.
    wav = audio.squeeze(0).cpu().numpy()
    n = len(midi)
    rms = np.zeros(n)
    for i in range(n):
        a = i * CREPE_HOP
        seg = wav[a: a + CREPE_HOP]
        if seg.size:
            rms[i] = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))

    return PitchTrack(HOP_S, midi, rms)


def main() -> None:
    ap = argparse.ArgumentParser(description="Prepara uma musica para karaoke")
    ap.add_argument("source", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default="htdemucs",
                    help="htdemucs (rapido) ou htdemucs_ft (melhor, ~4x mais lento)")
    ap.add_argument("--crepe", default="full", choices=["full", "tiny"])
    ap.add_argument("--device", default="auto", help="auto (placa NVIDIA se houver), cuda ou cpu")
    ap.add_argument("--keep-work", action="store_true")
    ap.add_argument("--no-lyrics", action="store_true", help="nao busca nem alinha a letra")
    ap.add_argument("--artist", help="artista, para achar a letra (padrao: nome do arquivo)")
    ap.add_argument("--title", help="titulo, para achar a letra (padrao: nome do arquivo)")
    ap.add_argument("--lyrics-text", type=Path, help="letra em .txt/.lrc, sem consultar a internet")
    args = ap.parse_args()

    if not args.source.exists():
        sys.exit(f"nao encontrei {args.source}")

    import lyrics
    args.device = lyrics.auto_device(args.device)
    print(f"[preparo] usando {'a placa de video' if args.device == 'cuda' else 'o processador'}")
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    work = out / "_work"

    vocals, inst = run_demucs(args.source, work, args.model, args.device)
    shutil.copy(vocals, out / "vocals.wav")
    shutil.copy(inst, out / "instrumental.wav")
    # volume nivelado: mede agora para a previa e o app ja nascerem no alvo
    import soundfile as _sf
    _x, _sr = _sf.read(str(out / "instrumental.wav"), dtype="float32", always_2d=True)
    (out / loudness.CACHE).write_text(json.dumps(loudness.measure(_x, _sr)), encoding="utf-8")
    del _x

    track = drop_weak_voice(extract_reference(out / "vocals.wav", args.device, args.crepe))
    cfg = ScoringConfig()
    notes = segment_notes(track, cfg)

    np.savez_compressed(out / "reference.npz",
                        midi=track.midi, rms=track.rms, hop=track.hop)
    (out / "notes.json").write_text(json.dumps(
        [{"start": round(n.start, 4), "end": round(n.end, 4), "midi": round(n.midi, 3)}
         for n in notes], indent=1))
    (out / "meta.json").write_text(json.dumps({
        "source": args.source.name,
        "demucs_model": args.model,
        "crepe_model": args.crepe,
        "hop_s": HOP_S,
        "notes": len(notes),
    }, indent=1))

    if not args.keep_work:
        shutil.rmtree(work, ignore_errors=True)

    # Altura do instrumental, para o cliente reconhecer microfone ouvindo a
    # caixa (scoring.speaker_bleed_pitch). ~5 s numa musica de 3 min.
    import soundfile as _sf
    inst_audio, inst_sr = _sf.read(str(out / "instrumental.wav"), dtype="float32", always_2d=True)
    np.save(out / "playback_pitch.npy", yin.track(inst_audio, inst_sr, hop_s=HOP_S))

    # Letra: etapa opcional. Falhar aqui nao invalida o pacote, que continua
    # cantavel sem letra (disponibilidade progressiva, PROJETO.md).
    if not args.no_lyrics:
        try:
            import lyrics
            res = lyrics.prepare_lyrics(out, args.artist, args.title, args.lyrics_text, args.device)
            print("\n" + lyrics.report(res))
        except Exception as e:
            print(f"\nletra nao gerada: {e}")

    voiced = int(track.voiced().sum())
    print(f"\n{len(notes)} notas, {voiced * HOP_S:.1f}s de vocal detectado")
    print(f"pronto em {out}")
    if notes:
        lo = min(n.midi for n in notes)
        hi = max(n.midi for n in notes)
        print(f"extensao: {hi - lo:.1f} semitons")


if __name__ == "__main__":
    main()
