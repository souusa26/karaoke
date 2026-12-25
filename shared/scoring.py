"""
scoring.py - Avaliacao de performance vocal.

Modulo puro: opera sobre arrays numpy, nao conhece audio, arquivos nem rede.
E o mesmo codigo que o servidor vai usar para calcular a nota oficial, entao
nada aqui pode depender de microfone, GPU ou estado global.

Convencoes:
  - Altura em MIDI fracionario (69.0 = A4 = 440 Hz). Facilita media e desvio,
    coisa que Hz nao permite porque a escala e logaritmica.
  - Quadros nao vozeados sao NaN, nunca zero. Zero e uma altura valida em MIDI.
  - Tempo sempre em segundos.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

import numpy as np

# Incrementar sempre que o algoritmo mudar de forma que altere notas ja
# calculadas. Fica gravado junto da performance para permitir recalculo
# em massa do historico quando os pesos forem recalibrados.
#   1  ate 22/12/2026
#   2  ritmo medido so nas notas em que o original tem ataque (onset_match)
SCORING_VERSION = 2


# --------------------------------------------------------------------------
# Estruturas
# --------------------------------------------------------------------------

@dataclass
class PitchTrack:
    """Contorno de altura amostrado em grade regular."""
    hop: float               # segundos entre quadros
    midi: np.ndarray         # float, NaN onde nao vozeado
    rms: np.ndarray          # float, amplitude linear
    t0: float = 0.0          # instante do primeiro quadro

    def times(self) -> np.ndarray:
        return self.t0 + np.arange(len(self.midi)) * self.hop

    def voiced(self) -> np.ndarray:
        return ~np.isnan(self.midi)

    def shifted(self, dt: float) -> "PitchTrack":
        """Mesma trilha com a base de tempo deslocada."""
        return PitchTrack(self.hop, self.midi, self.rms, self.t0 + dt)


@dataclass
class Note:
    start: float
    end: float
    midi: float

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class ScoringConfig:
    """Tudo que precisa de calibracao fica aqui, nada hardcoded no algoritmo."""

    # Tolerancias. sigma e o desvio onde a nota cai para ~0.37.
    pitch_sigma_cents: float = 60.0
    timing_sigma_s: float = 0.13
    stability_sigma_cents: float = 70.0

    # Pesos das dimensoes aditivas. Devem somar 1.0.
    w_pitch: float = 0.55
    w_timing: float = 0.22
    w_stability: float = 0.15
    w_dynamics: float = 0.08

    # Cobertura e afinacao entram tambem como multiplicadores, nao so como
    # parcelas da soma. Dois motivos concretos, medidos no test_slice:
    #   - cantar tres notas perfeitas e calar o resto da musica tirava 83 pontos
    #   - cantar alturas aleatorias no ritmo certo tirava 47 pontos
    # Numa soma ponderada pura, zerar uma dimensao ainda deixa o resto do peso
    # disponivel. Como multiplicador, afinacao ruim derruba o conjunto, que e
    # o comportamento esperado de karaoke.
    coverage_exponent: float = 0.8
    pitch_gate_exponent: float = 0.25

    # Segmentacao do contorno de referencia em notas.
    min_note_duration: float = 0.08
    max_pitch_jump: float = 0.9      # semitons, acima disso quebra a nota
    max_gap: float = 0.06            # segundos de silencio que quebram a nota
    median_filter_frames: int = 5

    # Analise por nota.
    onset_skip: float = 0.06         # ignora o ataque na medida de afinacao
    min_coverage_frac: float = 0.35  # abaixo disso a nota conta como nao cantada

    # Deteccao de ataque no contorno do usuario, para a dimensao de ritmo.
    onset_silence: float = 0.06      # silencio minimo antes de um ataque
    onset_search: float = 0.40       # janela de busca em torno da nota
    # So vale para o ritmo a nota em que o proprio original ataca, ou seja,
    # comeca ate onset_match depois de um silencio. As outras sao notas ligadas
    # (74% nas 39 musicas) e eram comparadas com o ataque de uma vizinha: a voz
    # original contra ela mesma tirava 54 de ritmo; agora tira 97 (22/12/2026).
    onset_match: float = 0.05

    # Alinhamento global.
    max_lag: float = 0.30            # busca de offset residual, segundos

    # Curva de exibicao. Precisa de calibracao com gravacoes reais.
    display_gamma: float = 1.0

    # Niveis faceis: nota cantada uma oitava acima ou abaixo conta como certa
    # nota a nota (o padrao so aceita uma oitava unica para a musica toda).
    fold_octaves: bool = False
    # Fracao da nota com voz para o acerto ao vivo (combo e brilho na pista).
    live_min_coverage: float = 0.4

    def weights_sum(self) -> float:
        return self.w_pitch + self.w_timing + self.w_stability + self.w_dynamics


# Niveis de dificuldade (pedido do usuario em 11/12/2026; afrouxados e
# "muito_facil" criado em 12/12/2026, porque o facil ainda pesava). "muito_dificil"
# e a configuracao original, sem mudanca. Os outros abrem as tolerancias
# (afinacao, ritmo, estabilidade), pesam menos a parte da musica nao cantada,
# curvam a nota final para cima e, do medio para baixo, aceitam nota cantada
# uma oitava acima ou abaixo. Valores escolhidos por simulacao (cantores
# sinteticos de 4 habilidades em 3 musicas), NAO calibrados com voz real.
# Media simulada com a versao 1 da nota, do bom ao desafinado:
#   muito_dificil 58 27 13 6 | dificil 76 48 29 17 | medio 84 67 50 35
#   facil 90 80 68 55        | muito_facil 93 87 80 70
# Versao 2, em 38 musicas (22/12/2026): voz igual ao original, frases fora do
# tempo em 150 ms, amador (0,6 semitom, 120 ms, 15% sem cantar) e quem canta
# OUTRA musica por cima. Nenhum desses casos perdeu ponto com a mudanca:
#   muito_dificil 93 62 40 8 | dificil 98 75 61 20 | medio 99 84 76 39
#   facil 100 91 86 57       | muito_facil 100 94 92 72
DIFFICULTIES: dict[str, dict] = {
    "muito_dificil": {},
    "dificil": {"pitch_sigma_cents": 100.0, "timing_sigma_s": 0.22, "stability_sigma_cents": 110.0,
                "coverage_exponent": 0.65, "pitch_gate_exponent": 0.22, "min_coverage_frac": 0.3,
                "display_gamma": 0.85},
    "medio": {"pitch_sigma_cents": 150.0, "timing_sigma_s": 0.30, "stability_sigma_cents": 160.0,
              "coverage_exponent": 0.5, "pitch_gate_exponent": 0.15, "min_coverage_frac": 0.25,
              "display_gamma": 0.75, "fold_octaves": True, "live_min_coverage": 0.35},
    "facil": {"pitch_sigma_cents": 220.0, "timing_sigma_s": 0.40, "stability_sigma_cents": 230.0,
              "coverage_exponent": 0.4, "pitch_gate_exponent": 0.1, "min_coverage_frac": 0.2,
              "display_gamma": 0.6, "fold_octaves": True, "live_min_coverage": 0.3},
    "muito_facil": {"pitch_sigma_cents": 300.0, "timing_sigma_s": 0.50, "stability_sigma_cents": 320.0,
                    "coverage_exponent": 0.3, "pitch_gate_exponent": 0.05, "min_coverage_frac": 0.15,
                    "display_gamma": 0.5, "fold_octaves": True, "live_min_coverage": 0.25},
}
DIFFICULTY_LABEL = {"muito_dificil": "Muito difícil", "dificil": "Difícil",
                    "medio": "Médio", "facil": "Fácil", "muito_facil": "Muito fácil"}
DEFAULT_DIFFICULTY = "muito_dificil"


WEAK_VOICE_DB = 40.0


def drop_weak_voice(track: PitchTrack, below_db: float = WEAK_VOICE_DB) -> PitchTrack:
    """Tira da referencia os quadros em que a trilha de voz esta quase muda.

    A referencia sai do vocals.wav do Demucs, mas a separacao deixa vazar um
    pouco de instrumento. Onde a voz esta 40 dB abaixo do normal da musica, o
    detector mede o instrumento (sanfona, sintetizador) e a nota passava a
    seguir o instrumental. Medido em 11/12/2026: 2 a 18% das notas de
    referencia por musica (Xamego 18%, Lua Cheia 12%, Loser 12%).
    """
    voiced = ~np.isnan(track.midi)
    if not voiced.any() or len(track.rms) != len(track.midi):
        return track
    db = 20.0 * np.log10(np.maximum(track.rms, 1e-9))
    floor = float(np.percentile(db[voiced], 95)) - below_db
    midi = track.midi.copy()
    midi[voiced & (db < floor)] = np.nan
    return PitchTrack(track.hop, midi, track.rms, track.t0)


def config_for(level: str | None) -> ScoringConfig:
    """ScoringConfig do nivel; nivel desconhecido = o original."""
    return ScoringConfig(**DIFFICULTIES.get(level or DEFAULT_DIFFICULTY, {}))


@dataclass
class ScoreBreakdown:
    total: float                       # 0 a 100
    pitch: float                       # 0 a 100, cada dimensao
    timing: float
    stability: float
    dynamics: float
    coverage: float
    octave_offset: int                 # semitons/12 aplicados ao usuario
    time_offset: float                 # offset residual detectado, segundos
    notes_total: int
    notes_attempted: int
    notes_with_onset: int              # quantas contribuiram para o ritmo
    per_note: list[dict[str, Any]] = field(default_factory=list)
    version: int = SCORING_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def summary(self) -> str:
        return (
            f"TOTAL {self.total:5.1f}\n"
            f"  afinacao    {self.pitch:5.1f}\n"
            f"  ritmo       {self.timing:5.1f}   ({self.notes_with_onset} notas com ataque)\n"
            f"  estabilidade{self.stability:5.1f}\n"
            f"  dinamica    {self.dynamics:5.1f}\n"
            f"  cobertura   {self.coverage:5.1f}   ({self.notes_attempted}/{self.notes_total} notas)\n"
            f"  oitava {self.octave_offset:+d}  offset {self.time_offset*1000:+.0f} ms"
        )


# --------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------

def hz_to_midi(f: np.ndarray | float) -> np.ndarray:
    f = np.asarray(f, dtype=float)
    out = np.full(f.shape, np.nan)
    ok = f > 0
    out[ok] = 69.0 + 12.0 * np.log2(f[ok] / 440.0)
    return out


def midi_to_hz(m: np.ndarray | float) -> np.ndarray:
    return 440.0 * 2.0 ** ((np.asarray(m, dtype=float) - 69.0) / 12.0)


def _median_filter_nan(x: np.ndarray, k: int) -> np.ndarray:
    """Mediana movel que ignora NaN, para tirar o jitter do contorno."""
    if k <= 1:
        return x.copy()
    half = k // 2
    pad = np.pad(x, half, mode="edge")
    out = np.empty_like(x)
    for i in range(len(x)):
        w = pad[i:i + k]
        w = w[~np.isnan(w)]
        out[i] = np.median(w) if w.size else np.nan
    return out


# --------------------------------------------------------------------------
# Referencia: contorno -> notas
# --------------------------------------------------------------------------

def segment_notes(track: PitchTrack, cfg: ScoringConfig | None = None) -> list[Note]:
    """
    Converte o contorno de F0 dos vocais isolados em uma sequencia de notas.

    Quebra em tres situacoes: silencio maior que max_gap, salto de altura maior
    que max_pitch_jump, ou fim do contorno. Notas curtas demais sao descartadas
    porque quase sempre sao artefato do pitch tracker, nao nota cantada.
    """
    cfg = cfg or ScoringConfig()
    midi = _median_filter_nan(track.midi, cfg.median_filter_frames)
    times = track.times()
    hop = track.hop

    notes: list[Note] = []
    start_i: int | None = None
    acc: list[float] = []

    def close(end_i: int) -> None:
        nonlocal start_i, acc
        if start_i is not None and acc:
            start = times[start_i]
            end = times[end_i - 1] + hop
            if end - start >= cfg.min_note_duration:
                notes.append(Note(float(start), float(end), float(np.median(acc))))
        start_i, acc = None, []

    gap_frames = max(1, int(round(cfg.max_gap / hop)))
    silent_run = 0

    for i, m in enumerate(midi):
        if np.isnan(m):
            silent_run += 1
            if start_i is not None and silent_run >= gap_frames:
                close(i - silent_run + 1)
            continue
        silent_run = 0
        if start_i is None:
            start_i, acc = i, [m]
            continue
        if abs(m - np.median(acc)) > cfg.max_pitch_jump:
            close(i)
            start_i, acc = i, [m]
        else:
            acc.append(m)

    if start_i is not None:
        close(len(midi) - silent_run if silent_run else len(midi))

    return notes


# --------------------------------------------------------------------------
# Alinhamento
# --------------------------------------------------------------------------

def estimate_octave_offset(notes: list[Note], user: PitchTrack) -> int:
    """
    Um homem cantando musica de mulher canta uma oitava abaixo e esta certo.
    Estima um unico deslocamento de oitava para a performance inteira.

    Deliberadamente global, e nao por nota: dobrar por nota deixaria alguem
    pular de oitava a vontade sem perder ponto.
    """
    diffs: list[float] = []
    for n in notes:
        seg = _note_segment(user, n.start, n.end)
        if seg.size:
            diffs.append(float(np.nanmedian(seg)) - n.midi)
    if not diffs:
        return 0
    return int(np.round(np.median(diffs) / 12.0))


def estimate_time_offset(
    ref: PitchTrack, user: PitchTrack, cfg: ScoringConfig | None = None
) -> float:
    """
    Offset residual entre as duas trilhas, por correlacao cruzada das mascaras
    de vozeamento.

    Se alguem esta 80 ms atrasado na musica inteira, isso e latencia de sistema
    que escapou da calibracao, nao intencao musical. Usa a mascara e nao a
    altura porque a mascara e robusta a quem canta desafinado.
    """
    cfg = cfg or ScoringConfig()
    a = ref.voiced().astype(float)
    b = user.voiced().astype(float)
    if a.sum() < 3 or b.sum() < 3:
        return 0.0

    a = a - a.mean()
    b = b - b.mean()
    max_lag = int(round(cfg.max_lag / ref.hop))
    n = max(len(a), len(b))
    a = np.pad(a, (0, n - len(a)))
    b = np.pad(b, (0, n - len(b)))

    corr = np.correlate(b, a, mode="full")
    center = len(a) - 1
    lo, hi = center - max_lag, center + max_lag + 1
    window = corr[max(0, lo):min(len(corr), hi)]
    if not window.size:
        return 0.0
    best = int(np.argmax(window)) + max(0, lo) - center
    # Positivo significa que o usuario esta atrasado em relacao a referencia.
    return best * ref.hop


# --------------------------------------------------------------------------
# Analise por nota
# --------------------------------------------------------------------------

def _note_segment(track: PitchTrack, start: float, end: float) -> np.ndarray:
    times = track.times()
    sel = (times >= start) & (times < end)
    seg = track.midi[sel]
    return seg[~np.isnan(seg)]


def _note_indices(track: PitchTrack, start: float, end: float) -> np.ndarray:
    times = track.times()
    return np.where((times >= start) & (times < end))[0]


def detect_onsets(user: PitchTrack, cfg: ScoringConfig) -> np.ndarray:
    """
    Instantes onde o usuario comeca a emitir som depois de pelo menos
    onset_silence de silencio. Trechos em legato nao produzem ataque e por
    isso simplesmente nao contribuem para a dimensao de ritmo.
    """
    voiced = user.voiced()
    times = user.times()
    need = max(1, int(round(cfg.onset_silence / user.hop)))
    onsets: list[float] = []
    for i in range(len(voiced)):
        if not voiced[i]:
            continue
        lo = max(0, i - need)
        if i == 0 or not voiced[lo:i].any():
            onsets.append(times[i])
    return np.array(onsets)


# --------------------------------------------------------------------------
# Pontuacao
# --------------------------------------------------------------------------

def combine(cfg: ScoringConfig, pitch: float, timing: float, stability: float,
            dynamics: float, coverage: float) -> float:
    """
    Junta as dimensoes (0 a 1) na nota de 0 a 100. E uma conta so para a nota
    do fim e para a que aparece durante a musica (engine/session.py).
    """
    additive = (
        cfg.w_pitch * pitch
        + cfg.w_timing * timing
        + cfg.w_stability * stability
        + cfg.w_dynamics * dynamics
    ) / max(1e-9, cfg.weights_sum())

    raw = (
        additive
        * (coverage ** cfg.coverage_exponent)
        * (pitch ** cfg.pitch_gate_exponent)
    )
    return 100.0 * (raw ** cfg.display_gamma)


def score_performance(
    ref_notes: list[Note],
    ref_track: PitchTrack,
    user_track: PitchTrack,
    cfg: ScoringConfig | None = None,
    apply_time_offset: bool = True,
) -> ScoreBreakdown:
    """
    Calcula a nota de uma performance contra a referencia extraida dos vocais.

    ref_notes   notas segmentadas da referencia
    ref_track   contorno da referencia, usado para dinamica e alinhamento
    user_track  contorno do usuario, ja compensado pela latencia conhecida
    """
    cfg = cfg or ScoringConfig()

    if not ref_notes:
        raise ValueError("referencia sem notas")

    time_offset = estimate_time_offset(ref_track, user_track, cfg)
    user = user_track.shifted(-time_offset) if apply_time_offset else user_track

    octave = estimate_octave_offset(ref_notes, user)
    user_midi_corrected = user.midi - 12.0 * octave
    user = PitchTrack(user.hop, user_midi_corrected, user.rms, user.t0)

    onsets = detect_onsets(user, cfg)
    ref_onsets = detect_onsets(ref_track, cfg)

    per_note: list[dict[str, Any]] = []
    pitch_num = pitch_den = 0.0
    stab_num = stab_den = 0.0
    timing_scores: list[float] = []
    attempted = 0

    for n in ref_notes:
        idx = _note_indices(user, n.start, n.end)
        total_frames = max(1, len(idx))
        voiced_idx = idx[~np.isnan(user.midi[idx])] if len(idx) else idx
        frac = len(voiced_idx) / total_frames

        entry: dict[str, Any] = {
            "start": round(n.start, 3),
            "midi": round(n.midi, 2),
            "coverage": round(frac, 3),
        }

        if frac < cfg.min_coverage_frac:
            entry.update(attempted=False, cents=None, pitch=0.0)
            per_note.append(entry)
            # Nota nao cantada nao entra na media de afinacao. A punicao vem
            # da cobertura, que e multiplicativa. Somar zero aqui seria punir
            # duas vezes pela mesma falha.
            continue

        attempted += 1

        # Afinacao: ignora o ataque, porque subir deslizando ate a nota e
        # articulacao normal em canto, nao erro.
        skip = int(round(cfg.onset_skip / user.hop))
        core = voiced_idx[voiced_idx >= (idx[0] + skip)]
        if core.size < 2:
            core = voiced_idx
        sung = user.midi[core]

        cents = (float(np.median(sung)) - n.midi) * 100.0
        if cfg.fold_octaves:
            cents = (cents + 600.0) % 1200.0 - 600.0
        p = float(np.exp(-((cents / cfg.pitch_sigma_cents) ** 2)))
        pitch_num += p * n.duration
        pitch_den += n.duration

        # Estabilidade: dispersao dentro da nota sustentada.
        spread = float(np.std(sung)) * 100.0
        s = float(np.exp(-((spread / cfg.stability_sigma_cents) ** 2)))
        stab_num += s * n.duration
        stab_den += n.duration

        # Ritmo: ataque do usuario mais proximo do inicio da nota, so onde o
        # original tambem ataca. Quem emenda uma pausa curta sem respirar nao
        # tem ataque por perto e a nota apenas nao conta: valendo zero, essa
        # pessoa cairia de 53 para 17 de ritmo cantando certo (medido).
        attacked = ref_onsets.size and np.min(np.abs(ref_onsets - n.start)) <= cfg.onset_match
        if onsets.size and attacked:
            d = np.abs(onsets - n.start)
            j = int(np.argmin(d))
            if d[j] <= cfg.onset_search:
                dev = float(onsets[j] - n.start)
                t = float(np.exp(-((dev / cfg.timing_sigma_s) ** 2)))
                timing_scores.append(t)
                entry["onset_dev_ms"] = round(dev * 1000, 1)

        entry.update(
            attempted=True,
            cents=round(cents, 1),
            pitch=round(p, 3),
            stability=round(s, 3),
            spread_cents=round(spread, 1),
        )
        per_note.append(entry)

    pitch = pitch_num / pitch_den if pitch_den else 0.0
    stability = stab_num / stab_den if stab_den else 0.0
    timing = float(np.mean(timing_scores)) if timing_scores else 0.0
    coverage = attempted / len(ref_notes)
    dynamics = _dynamics_score(ref_track, user)

    total = combine(cfg, pitch, timing, stability, dynamics, coverage)

    return ScoreBreakdown(
        total=round(total, 1),
        pitch=round(pitch * 100, 1),
        timing=round(timing * 100, 1),
        stability=round(stability * 100, 1),
        dynamics=round(dynamics * 100, 1),
        coverage=round(coverage * 100, 1),
        octave_offset=octave,
        time_offset=round(time_offset, 4),
        notes_total=len(ref_notes),
        notes_attempted=attempted,
        notes_with_onset=len(timing_scores),
        per_note=per_note,
    )


def _dynamics_score(ref: PitchTrack, user: PitchTrack) -> float:
    """
    Correlacao entre os envelopes de energia, cada um normalizado pelo proprio
    percentil 90.

    A normalizacao e o que torna a medida invariante a ganho: voz forte e voz
    fraca com a mesma intencao dinamica tiram a mesma nota. Isso importa em
    festa, onde cada pessoa canta com um volume diferente e o ganho de entrada
    nao pode ser ajustado a cada troca.
    """
    # Alinha pelos instantes, nao pelos indices. As duas trilhas podem ter t0
    # diferente depois da correcao de offset, e comparar indice com indice
    # nesse caso compara trechos que nao se correspondem.
    shift = int(round((user.t0 - ref.t0) / ref.hop))
    ui = np.arange(len(user.rms))
    ri = ui + shift
    keep = (ri >= 0) & (ri < len(ref.rms))
    ui, ri = ui[keep], ri[keep]
    if ui.size < 10:
        return 0.0

    mask = ref.voiced()[ri] & user.voiced()[ui]
    if mask.sum() < 10:
        return 0.0

    a = ref.rms[ri][mask].astype(float)
    b = user.rms[ui][mask].astype(float)
    pa, pb = np.percentile(a, 90), np.percentile(b, 90)
    if pa <= 0 or pb <= 0:
        return 0.0
    a, b = a / pa, b / pb

    if np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return 0.0
    r = float(np.corrcoef(a, b)[0, 1])
    return max(0.0, r)


# --------------------------------------------------------------------------
# Anti-fraude
# --------------------------------------------------------------------------

def speaker_bleed_ratio(
    mic_rms: np.ndarray,
    playback_rms: np.ndarray,
    vocal_mask: np.ndarray,
) -> float:
    """
    Detecta microfone apontado para a caixa de som.

    Correlacionar microfone com playback na musica inteira nao funciona: quem
    canta de verdade tambem canta nos trechos onde o vocal original canta, e a
    correlacao sai alta para todo mundo. Isso foi medido, a versao ingenua dava
    1.00 tanto para fraude quanto para performance honesta.

    O sinal que de fato separa os dois casos esta nos trechos SEM vocal:
    introducao, solo, intervalo entre frases. Ali quem canta esta calado e um
    microfone apontado para a caixa continua entregando energia correlacionada
    com o playback.

    vocal_mask  True onde a referencia tem vocal. A analise usa o complemento.
    """
    n = min(len(mic_rms), len(playback_rms), len(vocal_mask))
    if n < 50:
        return 0.0

    inst = ~np.asarray(vocal_mask[:n], bool)
    if inst.sum() < 50:
        return 0.0

    a = np.asarray(mic_rms[:n], float)[inst]
    b = np.asarray(playback_rms[:n], float)[inst]
    if np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return 0.0
    return float(abs(np.corrcoef(a, b)[0, 1]))


def speaker_bleed_pitch(
    mic_midi: np.ndarray,
    playback_midi: np.ndarray,
    vocal_mask: np.ndarray,
    hop: float = 0.01,
    max_lag_s: float = 0.15,
    control_shifts_s: tuple[float, ...] = (-7.0, -5.0, -3.0, 3.0, 5.0, 7.0),
    tolerance_st: float = 0.5,
) -> dict[str, float]:
    """
    Detecta o microfone ouvindo a caixa de som pela NOTA, nao pelo volume.

    speaker_bleed_ratio compara volumes e falha quando o instrumental tem
    volume quase constante (forro, sertanejo): medido numa tentativa real em
    que o microfone captou a musica, deu 0,106 e a tentativa passou.

    Aqui: nos trechos SEM vocal (onde quem canta esta calado), conta em
    quantos quadros o microfone esta na mesma nota que o instrumental,
    qualquer oitava. Compara com o acaso, medido deslocando o instrumental
    alguns segundos. Caixa vazando da um pico no atraso certo, bem acima do
    acaso; voz de verdade fica no nivel do acaso.

    As tres entradas precisam estar na mesma grade (mesmo instante por
    indice). Devolve:
        excess   (pico - acaso) / (1 - acaso), 0 a 1; a decisao usa este
        match    fracao no melhor atraso
        chance   fracao media nos deslocamentos de controle
        lag_s    atraso do pico
        frames   quadros usados no pico (sem vocal, os dois com altura)
    """
    n = min(len(mic_midi), len(playback_midi), len(vocal_mask))
    out = {"excess": 0.0, "match": 0.0, "chance": 0.0, "lag_s": 0.0, "frames": 0}
    if n < 100:
        return out
    mic = np.asarray(mic_midi[:n], float)
    pb = np.asarray(playback_midi[:n], float)
    quiet = ~np.asarray(vocal_mask[:n], bool)

    def frac(shift: int) -> tuple[float, int]:
        a = mic[max(0, -shift): n - max(0, shift)]
        b = pb[max(0, shift): n - max(0, -shift)]
        q = quiet[max(0, -shift): n - max(0, shift)]
        m = q & ~np.isnan(a) & ~np.isnan(b)
        k = int(m.sum())
        if k == 0:
            return 0.0, 0
        d = (a[m] - b[m] + 6.0) % 12.0 - 6.0
        return float(np.mean(np.abs(d) < tolerance_st)), k

    L = int(round(max_lag_s / hop))
    best, best_lag, best_k = 0.0, 0, 0
    for lag in range(-L, L + 1):
        f, k = frac(lag)
        if k >= 50 and f > best:
            best, best_lag, best_k = f, lag, k
    ctrl = [frac(int(round(s / hop))) for s in control_shifts_s]
    ctrl = [f for f, k in ctrl if k >= 50]
    if best_k < 50 or not ctrl:
        out["frames"] = best_k
        return out
    chance = float(np.mean(ctrl))
    excess = max(0.0, (best - chance) / max(1e-6, 1.0 - chance))
    return {"excess": round(excess, 3), "match": round(best, 3), "chance": round(chance, 3),
            "lag_s": round(best_lag * hop, 2), "frames": best_k}
