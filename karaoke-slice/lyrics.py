"""
lyrics.py - Letra sincronizada por palavra, com verificacao da sincronia.

Roda no servidor, depois do prepare.py, sobre a pasta preparada:

    python lyrics.py ./preparado
    python lyrics.py ./preparado --artist "Joao Gomes" --title "Dengo (Ao Vivo)"
    python lyrics.py ./preparado --text letra.txt      # sem internet: letra colada

Tres etapas:

1. TEXTO. Busca no LRCLIB (lrclib.net). So o texto e confiavel: os tempos do
   LRCLIB costumam ser de outra gravacao (estudio, outra edicao do clipe), e a
   diferenca chega a segundos. Sao usados apenas como conferencia.

2. TEMPO. Alinhamento forcado do texto na voz isolada (vocals.wav), com o
   modelo MMS_FA do torchaudio. Da inicio e fim de cada palavra medidos no
   audio desta gravacao. Um token coringa (*) entre as linhas absorve plateia,
   improviso e trechos que a letra nao tem.

3. VERIFICACAO. Tres sinais independentes por linha:
     - confianca do alinhador em cada palavra;
     - a palavra cai onde a referencia de melodia (CREPE) tem voz;
     - o inicio da linha bate com o LRCLIB depois de descontado o atraso
       global entre as duas gravacoes.
   Linha que falha e marcada como duvidosa no lyrics.json e no relatorio.
   O objetivo e saber ONDE a sincronia nao e confiavel, nao esconder.

Saida: lyrics.json no pacote, e titulo/artista gravados em meta.json.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

LRCLIB = "https://lrclib.net/api"
GENERIC = {"ao", "vivo", "live", "dvd", "remix", "version", "versao", "feat", "ft",
           "acustico", "acoustic", "oficial", "official", "clipe", "video", "audio"}
# Palavras que nao identificam uma musica: nao contam para dizer que o titulo bate
STOPWORDS = {"de", "da", "do", "das", "dos", "a", "o", "as", "os", "e", "em", "no", "na", "um", "uma",
             "the", "of", "and", "a", "an", "to", "in", "on", "my", "me", "i", "you", "la", "el", "y"}
# 11/12/2026: um tom de teste chamado "Tom de Teste" recebeu a letra e o nome de
# "Tom de Pele" (outra musica). Agora a entrada so e aceita se o titulo bater e
# a duracao for parecida; senao a letra e transcrita da propria voz.
MIN_TITLE_HIT = 0.75
DUR_TOL_S, DUR_TOL_FRAC = 30.0, 0.25
USER_AGENT = "karaoke-local/0.1 (uso domestico)"
LYRICS_VERSION = 2          # 2: trechos cantados sem letra no LRCLIB sao transcritos (Whisper)

# Limiares da verificacao. Valores iniciais, conferidos na primeira musica.
WORD_SCORE_OK = 0.35       # palavra "confiante" no relatorio (so informativo)
WORD_SCORE_MIN = 0.05      # linha abaixo disto: alinhador perdido. O modelo e de
                           # fala; em canto a mediana medida foi 0.17, entao a
                           # confianca sozinha nao reprova uma linha.
ONSET_OK_S = 0.35          # inicio da linha ate a entrada da voz na referencia
# Letra completa (11/12/2026): o LRCLIB e escrito por gente e costuma pular
# abertura, repeticoes e final. Trecho com voz na referencia e sem nenhuma
# linha vira lacuna, e a lacuna e transcrita pelo Whisper na trilha da voz.
GAP_MIN_S = 1.5            # lacuna menor que isto e respiro, nao letra faltando
GAP_JOIN_S = 0.5           # furos de voz menores que isto nao partem a lacuna
# A linha fica na tela ate a seguinte comecar. Nota esticada depois da ultima
# palavra (God Is: o coro segura "darkness, oh" por 12 s) nao e letra
# faltando. Conta como coberto ate LINE_HOLD_S depois do fim da linha, sem
# passar do inicio da seguinte; refrao ou final faltando continuam aparecendo.
LINE_HOLD_S = 4.0
FILL_PROB_MIN = 0.5        # confianca media do Whisper no trecho (exp(avg_logprob))
FILL_NO_SPEECH_MAX = 0.6
FILL_COMPRESSION_MAX = 2.4 # texto que se repete demais = Whisper em laco
# Segundo juiz: o alinhador (MMS) precisa reconhecer no audio o texto que o
# Whisper escreveu. Medido em God Is: frases inventadas ("Thank you", "They're
# happy") ficam entre 0,00 e 0,06; linhas certas do LRCLIB, mediana 0,49.
FILL_ALIGN_MIN = 0.15
WHISPER_REPO = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
# Frases que o Whisper inventa em trecho sem fala (vem das legendas de video
# com que foi treinado). Medido: "I'll see you next time" no fim de God Is.
HALLUCINATIONS = ("see you next time", "thanks for watching", "thank you for watching",
                  "subscribe", "obrigado por assistir", "inscreva se", "legendas pela comunidade",
                  "amara org", "legenda adriana", "transcricao")
WINDOW_PAD_S = 0.7         # folga da janela de alinhamento em torno do LRC
VOICE_OVERLAP_OK = 0.5     # fracao da palavra com voz na referencia
VOICE_TOLERANCE_S = 0.12   # folga nas bordas: consoantes nao tem altura
LRC_DEVIATION_OK = 1.0     # segundos, depois de descontar o atraso global


# --------------------------------------------------------------------------
# Texto
# --------------------------------------------------------------------------

@dataclass
class LrcLine:
    start: float | None
    text: str


def parse_lrc(lrc: str) -> list[LrcLine]:
    out: list[LrcLine] = []
    for raw in lrc.splitlines():
        stamps = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", raw)
        text = re.sub(r"\[[^\]]*\]", "", raw).strip()
        if not text:
            continue
        if stamps:
            for m, s in stamps:
                out.append(LrcLine(int(m) * 60 + float(s), text))
        else:
            out.append(LrcLine(None, text))
    out.sort(key=lambda l: (l.start is None, l.start or 0))
    return out


def _http_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def _norm_words(s: str) -> set[str]:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return set(re.findall(r"[a-z0-9]+", s))


def guess_query(source: str) -> str:
    """Nome de arquivo baixado da internet -> termos de busca."""
    stem = Path(source).stem
    stem = re.sub(r"(\d{2,3}-?)?(ytshorts|savetube|y2mate|yt1s)\b.*$", "", stem, flags=re.I)
    return " ".join(w for w in re.split(r"[-_.\s]+", stem) if w and not w.isdigit())


def _queries(query: str) -> list[str]:
    """A busca do LRCLIB exige todos os termos. Nome de arquivo traz lixo
    ("cantor", "dvd", local do show), entao tenta a frase inteira e depois
    janelas de 2 e 3 palavras, sem repetir."""
    words = []
    for w in query.split():
        if w.lower() not in (x.lower() for x in words):
            words.append(w)
    out = [" ".join(words)]
    for n in (3, 2):
        for i in range(len(words) - n + 1):
            q = " ".join(words[i:i + n])
            if q not in out:
                out.append(q)
    return out[:12]


def search_lrclib(artist: str | None, title: str | None, query: str | None,
                  duration: float, live_hint: bool) -> dict | None:
    """Escolhe a melhor entrada: mais termos em comum com o nome do arquivo,
    versao ao vivo quando o arquivo e ao vivo, letra sincronizada e duracao
    mais proxima, nesta ordem."""
    if artist and title:
        urls = [f"{LRCLIB}/search?" + urllib.parse.urlencode({"artist_name": artist, "track_name": title})]
    else:
        urls = [f"{LRCLIB}/search?" + urllib.parse.urlencode({"q": q}) for q in _queries(query or "")]
    pool: dict[int, dict] = {}
    for url in urls:
        for r in _http_json(url):
            if r.get("syncedLyrics") or r.get("plainLyrics"):
                pool[r["id"]] = r
        if pool and len(urls) > 1 and url == urls[0]:
            break                     # a frase inteira ja achou: nao precisa das janelas
    if not pool:
        return None
    want = _norm_words(" ".join(x for x in (artist, title, query) if x))

    def title_hit(r: dict) -> float:
        # O que decide e o TITULO estar no nome do arquivo. Sem isso, outra
        # faixa do mesmo DVD ganhava por ter o nome do album em comum.
        core = _norm_words(r.get("trackName", "")) - _norm_words(r.get("artistName", "")) - GENERIC - STOPWORDS
        return len(core & want) / len(core) if core else 0.0

    def plausible(r: dict) -> bool:
        if title_hit(r) < MIN_TITLE_HIT:
            return False
        d = float(r.get("duration") or 0)
        return not d or abs(d - duration) <= max(DUR_TOL_S, DUR_TOL_FRAC * duration)

    def rank(r: dict) -> tuple:
        name = f"{r.get('artistName', '')} {r.get('trackName', '')} {r.get('albumName', '')}"
        overlap = len(want & _norm_words(name))
        is_live = bool(re.search(r"ao vivo|live", name, re.I))
        live_ok = 1 if is_live == live_hint else 0
        synced = 1 if r.get("syncedLyrics") else 0
        dur = abs(float(r.get("duration") or 0) - duration)
        return (title_hit(r), live_ok, synced, -dur, overlap)

    ok = [r for r in pool.values() if plausible(r)]
    return max(ok, key=rank) if ok else None


# --------------------------------------------------------------------------
# Alinhamento
# --------------------------------------------------------------------------

@dataclass
class Word:
    text: str            # como aparece na tela
    norm: str            # como o alinhador le
    start: float = 0.0
    end: float = 0.0
    score: float = 0.0
    voiced: float = 0.0


@dataclass
class Line:
    text: str
    lrc_start: float | None
    words: list[Word] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    origin: str = "lrclib"   # lrclib | arquivo | transcrita

    @property
    def start(self) -> float:
        return self.words[0].start if self.words else 0.0

    @property
    def end(self) -> float:
        return self.words[-1].end if self.words else 0.0


def normalize_for_aligner(word: str, alphabet: set[str]) -> str:
    s = unicodedata.normalize("NFKD", word.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("ç", "c")
    return "".join(c for c in s if c in alphabet)


_EMISSION: dict = {}


def _emission(vocals: Path, device: str):
    key = (str(vocals), vocals.stat().st_mtime, device)
    if key not in _EMISSION:
        _EMISSION.clear()
        _EMISSION[key] = _emission_compute(vocals, device)
    return _EMISSION[key]


def _emission_compute(vocals: Path, device: str):
    import soundfile as sf
    import torch
    import torchaudio
    from torchaudio.pipelines import MMS_FA as bundle

    data, sr = sf.read(str(vocals), dtype="float32", always_2d=True)
    wav = torch.from_numpy(data.mean(axis=1)).unsqueeze(0)
    wav = torchaudio.functional.resample(wav, sr, bundle.sample_rate)
    model = bundle.get_model(with_star=True).to(device).eval()
    with torch.inference_mode():
        # Em pedacos de 30 s: a musica inteira de uma vez nao cabe com folga
        # na VRAM. O alinhamento e feito depois sobre a emissao concatenada.
        chunk = 30 * bundle.sample_rate
        ems = []
        for i in range(0, wav.shape[1], chunk):
            piece = wav[:, i:i + chunk]
            if piece.shape[1] >= 400:
                ems.append(model(piece.to(device))[0].cpu())
        emission = torch.cat(ems, dim=1)
    spf = wav.shape[1] / emission.shape[1] / bundle.sample_rate
    return emission, spf, bundle.get_dict(star="*")


def _align_words(emission, words: list[Word], dictionary: dict, frame0: int, spf: float) -> bool:
    """Alinha uma sequencia de palavras numa fatia da emissao. Coringas nas
    pontas e entre palavras absorvem plateia e improviso."""
    import torch
    import torchaudio

    ws = [w for w in words if w.norm]
    if not ws:
        return False
    seq = ["*"] + [w.norm for w in ws] + ["*"]
    targets = torch.tensor([[dictionary[c] for word in seq for c in word]], dtype=torch.int32)
    if emission.shape[1] < targets.shape[1] * 2:
        return False                       # janela curta demais para o texto
    ali, scores = torchaudio.functional.forced_align(emission, targets, blank=0)
    spans = torchaudio.functional.merge_tokens(ali[0], scores[0].exp())
    k = len(seq[0])
    for w in ws:
        sp = spans[k:k + len(w.norm)]
        k += len(w.norm)
        w.start = (frame0 + sp[0].start) * spf
        w.end = (frame0 + sp[-1].end) * spf
        dur = sum(x.end - x.start for x in sp)
        w.score = float(sum(x.score * (x.end - x.start) for x in sp) / max(1, dur))
    return True


def align(vocals: Path, lines: list[Line], device: str) -> str:
    """Preenche start/end/score de cada palavra, medidos no audio.

    Com letra sincronizada (LRC): cada linha e alinhada numa janela em torno
    do seu tempo no LRCLIB, depois de medido o atraso global entre as duas
    gravacoes. Medido na primeira musica: o alinhamento da musica inteira de
    uma vez escorregava ate 9 s no fim; por janela, nao.
    Sem tempos (texto puro): alinhamento da musica inteira de uma vez.
    Devolve o metodo usado.
    """
    import torch

    emission, spf, dictionary = _emission(vocals, device)
    alphabet = {c for c in dictionary if len(c) == 1 and c not in "-*|"}
    for line in lines:
        for w in line.words:
            w.norm = normalize_for_aligner(w.text, alphabet)

    # 1) global: base para tudo e unica fonte quando nao ha tempos
    words = [w for l in lines for w in l.words]
    _align_words(emission, words, dictionary, 0, spf)
    method = "global"

    timed = [l for l in lines if l.lrc_start is not None]
    if len(timed) == len(lines) and len(lines) > 1:
        # 2) atraso global LRCLIB -> esta gravacao, robusto a linhas perdidas
        offset = float(np.median([l.start - l.lrc_start for l in lines if l.words]))
        n_frames = emission.shape[1]
        for i, line in enumerate(lines):
            a = line.lrc_start + offset - WINDOW_PAD_S
            nxt = lines[i + 1].lrc_start + offset if i + 1 < len(lines) else a + WINDOW_PAD_S + 12.0
            b = max(nxt, line.lrc_start + offset + 1.0) + WINDOW_PAD_S
            fa, fb = max(0, int(a / spf)), min(n_frames, int(b / spf))
            if fb - fa < 10:
                continue
            _align_words(emission[:, fa:fb], line.words, dictionary, fa, spf)
        method = "janela por linha do LRCLIB"

        # 3) Linha que o alinhador pos longe do tempo marcado no LRCLIB:
        # tenta de novo numa janela justa; se ainda escapar, vale o tempo do
        # LRCLIB, com as palavras distribuidas pelo tamanho. Medido em God Is:
        # a primeira linha (3,2 s no LRCLIB) ia para 10,5 s e abria 7 s de voz
        # sem letra na tela.
        for i, line in enumerate(lines):
            if not line.words:
                continue
            want = line.lrc_start + offset
            if abs(line.start - want) <= LRC_DEVIATION_OK:
                continue
            nxt = lines[i + 1].lrc_start + offset if i + 1 < len(lines) else want + 8.0
            span = max(1.0, min(nxt - want, 0.5 * len(line.words) + 1.5))
            fa = max(0, int((want - 0.3) / spf))
            fb = min(n_frames, int((want + span + 0.3) / spf))
            if fb - fa >= 10:
                _align_words(emission[:, fa:fb], line.words, dictionary, fa, spf)
            if abs(line.start - want) > LRC_DEVIATION_OK:
                total = sum(max(1, len(w.text)) for w in line.words)
                t, dur = want, max(0.6, min(nxt - want - 0.15, span))
                for w in line.words:
                    d = dur * max(1, len(w.text)) / total
                    w.start, w.end, w.score = t, t + d, 0.0
                    t += d
                line.flags.append("tempo do LRCLIB (alinhador nao achou)")

        # 4) Ordem e sem sobreposicao: cada linha comeca depois do fim da
        # anterior. As janelas por linha se sobrepoem, e o alinhador as vezes
        # punha duas linhas no mesmo lugar (Xamego: "Ai que xamego bom" duas
        # vezes em 52,47 s); na tela a primeira sumia em 0,1 s.
        # So conta como choque quando a linha comeca junto ou antes da
        # anterior (a anterior quase nao aparece). Final de palavra esticado
        # por cima do inicio da seguinte e normal e nao mexe em nada.
        prev = None
        for i, line in enumerate(lines):
            if not line.words:
                continue
            if prev is not None:
                gap = line.start - prev.start
                lrc_gap = line.lrc_start - prev.lrc_start
                if gap < 0.6 and gap < 0.5 * lrc_gap:
                    want = max(prev.start + min(lrc_gap, 0.8), line.lrc_start + offset)
                    nxt = lines[i + 1].lrc_start + offset if i + 1 < len(lines) else want + 8.0
                    total = sum(max(1, len(w.text)) for w in line.words)
                    t, dur = want, max(0.8, min(max(nxt, want + 0.8) - want - 0.1, 0.5 * len(line.words) + 1.0))
                    for w in line.words:
                        d = dur * max(1, len(w.text)) / total
                        w.start, w.end, w.score = t, t + d, 0.0
                        t += d
                    line.flags.append("tempo do LRCLIB (sobrepunha a anterior)")
            prev = line

    # Palavras so de pontuacao herdam o tempo da vizinha
    for line in lines:
        prev = None
        for w in line.words:
            if not w.norm:
                if prev:
                    w.start, w.end, w.score = prev.end, prev.end, prev.score
            else:
                prev = w
        if line.words and not line.words[0].norm:
            nxt_w = next((w for w in line.words if w.norm), None)
            if nxt_w:
                line.words[0].start = line.words[0].end = nxt_w.start
    del torch
    return method


# --------------------------------------------------------------------------
# Letra completa: lacunas e transcricao
# --------------------------------------------------------------------------

def _covered(lines: list[Line], n: int, hop: float) -> np.ndarray:
    """Quadros em que alguma linha esta na tela (com a folga LINE_HOLD_S)."""
    cov = np.zeros(n, bool)
    ls = sorted((l for l in lines if l.words), key=lambda l: l.start)
    for i, l in enumerate(ls):
        end = l.end + LINE_HOLD_S
        if i + 1 < len(ls):
            end = min(end, max(l.end + GAP_JOIN_S, ls[i + 1].start))
        cov[max(0, int(l.start / hop)):max(0, int(end / hop))] = True
    return cov


def voiced_gaps(lines: list[Line], ref_midi: np.ndarray, hop: float) -> list[tuple[float, float]]:
    """Trechos de GAP_MIN_S+ com voz na referencia e nenhuma linha na tela."""
    voiced = ~np.isnan(ref_midi)
    cov = _covered(lines, len(voiced), hop)
    idx = np.where(voiced & ~cov)[0]
    out: list[tuple[float, float]] = []
    if not idx.size:
        return out
    start = prev = idx[0]
    for j in idx[1:]:
        if (j - prev) * hop > GAP_JOIN_S:
            if (prev - start) * hop >= GAP_MIN_S:
                out.append((start * hop, (prev + 1) * hop))
            start = j
        prev = j
    if (prev - start) * hop >= GAP_MIN_S:
        out.append((start * hop, (prev + 1) * hop))
    return out


def coverage(lines: list[Line], ref_midi: np.ndarray, hop: float) -> float:
    """Fracao dos quadros com voz que tem uma linha de letra por cima."""
    voiced = ~np.isnan(ref_midi)
    cov = _covered(lines, len(voiced), hop)
    return float((voiced & cov).sum() / max(1, voiced.sum()))


_PT = {"que", "nao", "eu", "voce", "pra", "meu", "minha", "de", "com", "um", "uma", "e", "o", "a", "do", "da", "no", "na", "te", "se", "mais"}
_EN = {"the", "you", "i", "and", "my", "me", "is", "to", "it", "in", "of", "your", "that", "on", "for", "we", "be", "all"}


def guess_language(lines: list[Line]) -> str | None:
    words = [w for l in lines for w in _norm_words(l.text)]
    if len(words) < 8:
        return None
    pt = sum(w in _PT for w in words)
    en = sum(w in _EN for w in words)
    return "pt" if pt > en else "en" if en > pt else None


_WHISPER = None


def _whisper(device: str):
    global _WHISPER
    if _WHISPER is None:
        import os
        import torch
        # o CTranslate2 usa o cuBLAS e o cuDNN que ja vem com o torch
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(str(Path(torch.__file__).parent / "lib"))
        from faster_whisper import WhisperModel
        from huggingface_hub import snapshot_download
        try:
            path = snapshot_download(WHISPER_REPO, local_files_only=True)
        except Exception:
            path = snapshot_download(WHISPER_REPO)
        _WHISPER = WhisperModel(path, device=device if device != "cpu" else "cpu",
                                compute_type="float16" if device != "cpu" else "int8")
    return _WHISPER


def _clean(s: str) -> str:
    return " ".join(sorted(_norm_words(s), key=s.lower().find))


def transcribe_gaps(vocals: Path, gaps: list[tuple[float, float]], lang: str | None,
                    device: str) -> tuple[list[Line], dict]:
    """Transcreve so as lacunas. Devolve linhas novas (origin=transcrita) e
    um resumo do que foi aceito e recusado."""
    import soundfile as sf
    from scipy.signal import resample_poly

    info = {"gaps": len(gaps), "segments": 0, "accepted": 0, "rejected": [], "language": lang}
    if not gaps:
        return [], info
    model = _whisper(device)
    data, sr = sf.read(str(vocals), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if lang is None:          # detecta na lacuna mais longa e usa em todas
        a, b = max(gaps, key=lambda g: g[1] - g[0])
        x = resample_poly(mono[int(a * sr):int(b * sr)], 16000, sr).astype(np.float32)
        _segs, det = model.transcribe(x, vad_filter=False, without_timestamps=True)
        list(_segs)
        lang = det.language
        info["language"] = lang
    out: list[Line] = []
    pad = 0.4
    for a, b in gaps:
        a0 = max(0.0, a - pad)
        x = resample_poly(mono[int(a0 * sr):int((b + pad) * sr)], 16000, sr).astype(np.float32)
        segs, _ = model.transcribe(x, language=lang, vad_filter=False, word_timestamps=True,
                                   condition_on_previous_text=False, beam_size=5)
        for sg in segs:
            info["segments"] += 1
            text = sg.text.strip()
            prob = float(np.exp(sg.avg_logprob))
            why = None
            if not re.search(r"[^\W\d_]", text):
                why = "sem palavras"
            elif prob < FILL_PROB_MIN:
                why = f"confianca {prob:.2f}"
            elif sg.no_speech_prob > FILL_NO_SPEECH_MAX:
                why = "sem fala"
            elif sg.compression_ratio > FILL_COMPRESSION_MAX:
                why = "texto em laco"
            elif any(h in _clean(text) for h in HALLUCINATIONS):
                why = "frase inventada conhecida"
            if why:
                info["rejected"].append({"t": round(a0 + sg.start, 1), "text": text[:60], "why": why})
                continue
            ws = [Word(w.word.strip(), "", a0 + w.start, a0 + w.end, float(w.probability))
                  for w in (sg.words or []) if w.word.strip()]
            ws = [w for w in ws if a - 0.6 <= w.start <= b + 0.6]
            if not ws:
                continue
            info["accepted"] += 1
            # quebra em linhas de karaoke: pausa, pontuacao ou 8 palavras
            cur: list[Word] = []
            for i, w in enumerate(ws):
                cur.append(w)
                nxt = ws[i + 1] if i + 1 < len(ws) else None
                brk = (nxt is None or nxt.start - w.end > 0.7 or len(cur) >= 8
                       or (re.search(r"[.!?;,]$", w.text) and len(cur) >= 4))
                if brk:
                    out.append(Line(" ".join(x.text for x in cur), None, cur,
                                    ["transcrita automaticamente"], "transcrita"))
                    cur = []
    return out, info


def refine_transcribed(vocals: Path, lines: list[Line], device: str,
                       info: dict | None = None) -> list[Line]:
    """Passa as linhas transcritas pelo mesmo alinhador das demais, numa
    janela em volta do que o Whisper marcou. So fica a linha que o alinhador
    confirma (FILL_ALIGN_MIN); as outras vao para info["rejected"]."""
    if not lines:
        return []
    emission, spf, dictionary = _emission(vocals, device)
    alphabet = {c for c in dictionary if len(c) == 1 and c not in "-*|"}
    n = emission.shape[1]
    kept = []
    for l in lines:
        for w in l.words:
            w.norm = normalize_for_aligner(w.text, alphabet)
        fa = max(0, int((l.words[0].start - 0.4) / spf))
        fb = min(n, int((l.words[-1].end + 0.4) / spf))
        ok = fb - fa >= 10 and _align_words(emission[:, fa:fb], l.words, dictionary, fa, spf)
        ws = [w for w in l.words if w.norm]
        score = float(np.mean([w.score for w in ws])) if ok and ws else 0.0
        if score >= FILL_ALIGN_MIN:
            kept.append(l)
        elif info is not None:
            info["rejected"].append({"t": round(l.words[0].start, 1), "text": l.text[:60],
                                     "why": f"alinhador nao confirma ({score:.2f})"})
    if info is not None:
        info["lines_kept"] = len(kept)
    return kept


# --------------------------------------------------------------------------
# Verificacao
# --------------------------------------------------------------------------

def _onsets(voiced: np.ndarray, hop: float) -> np.ndarray:
    """Inicios de trecho com voz na referencia, depois de silencio de 80 ms+."""
    gap = int(round(0.08 / hop))
    out, silent = [], gap
    for i, v in enumerate(voiced):
        if v:
            if silent >= gap:
                out.append(i * hop)
            silent = 0
        else:
            silent += 1
    return np.array(out)


def verify(lines: list[Line], ref_midi: np.ndarray, hop: float) -> dict:
    """Tres juizes independentes por linha: o LRCLIB (tempo marcado por
    gente), a melodia de referencia (onde ha voz e onde a voz comeca) e a
    propria confianca do alinhador."""
    voiced = ~np.isnan(ref_midi)
    tol = int(round(VOICE_TOLERANCE_S / hop))
    onsets = _onsets(voiced, hop)

    def onset_dist(t: float) -> float:
        return float(np.min(np.abs(onsets - t))) if onsets.size else 99.0

    def legato(t: float) -> bool:
        """Linha que comeca com a voz ja soando: nao ha inicio para conferir."""
        i = int(t / hop)
        a = max(0, i - int(0.3 / hop))
        # 80% e nao 100%: o CREPE fura a voz por 10 a 70 ms em consoantes, e
        # esses furos nao contam como entrada (o _onsets exige 80 ms de silencio).
        return bool(voiced[a:i + 1].mean() >= 0.8) if i < len(voiced) else False

    for line in lines:
        for w in line.words:
            if not w.norm:
                continue
            a = max(0, int(w.start / hop) - tol)
            b = min(len(voiced), int(np.ceil(w.end / hop)) + tol)
            w.voiced = float(voiced[a:b].mean()) if b > a else 0.0

    diffs = [l.start - l.lrc_start for l in lines if l.lrc_start is not None and l.words]
    offset = float(np.median(diffs)) if diffs else 0.0

    d_ali, d_lrc = [], []
    for line in lines:
        ws = [w for w in line.words if w.norm]
        if not ws:
            continue
        score = float(np.mean([w.score for w in ws]))
        vo = float(np.mean([w.voiced for w in ws]))
        if score < WORD_SCORE_MIN:
            line.flags.append("alinhador sem confianca")
        if vo < VOICE_OVERLAP_OK:
            line.flags.append("palavras fora dos trechos com voz")
        if line.lrc_start is not None and abs(line.start - line.lrc_start - offset) > LRC_DEVIATION_OK:
            line.flags.append(f"difere do LRCLIB em {line.start - line.lrc_start - offset:+.1f}s")
        if not legato(line.start):
            d = onset_dist(line.start)
            d_ali.append(d)
            if line.lrc_start is not None:
                d_lrc.append(onset_dist(line.lrc_start + offset))
            if d > ONSET_OK_S:
                line.flags.append(f"inicio a {d:.2f}s da entrada da voz")

    words = [w for l in lines for w in l.words if w.norm]
    return {
        "lines": len(lines),
        "lines_ok": sum(1 for l in lines if not l.flags),
        "words": len(words),
        "words_confident": sum(1 for w in words if w.score >= WORD_SCORE_OK),
        "words_on_voice": sum(1 for w in words if w.voiced >= VOICE_OVERLAP_OK),
        "lrclib_offset_s": round(offset, 2),
        "lrclib_lines_compared": len(diffs),
        # Juiz independente: distancia ate a entrada da voz na referencia.
        # Comparar alinhado x LRCLIB diz qual dos dois acerta mais o inicio.
        "onset_median_aligned_s": round(float(np.median(d_ali)), 3) if d_ali else None,
        "onset_median_lrclib_s": round(float(np.median(d_lrc)), 3) if d_lrc else None,
        "onset_lines_checked": len(d_ali),
        "thresholds": {
            "word_score_min": WORD_SCORE_MIN, "voice_overlap": VOICE_OVERLAP_OK,
            "voice_tolerance_s": VOICE_TOLERANCE_S, "lrc_deviation_s": LRC_DEVIATION_OK,
            "onset_s": ONSET_OK_S,
        },
    }


# --------------------------------------------------------------------------
# Programa
# --------------------------------------------------------------------------

def build_lines(lrc: list[LrcLine]) -> list[Line]:
    return [Line(l.text, l.start, [Word(t, "") for t in l.text.split()]) for l in lrc]


def prepare_lyrics(pkg: Path, artist: str | None = None, title: str | None = None,
                   text_file: Path | None = None, device: str = "cuda",
                   no_fill: bool = False) -> dict:
    meta_path = pkg / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    ref = np.load(pkg / "reference.npz")
    ref_midi, hop = ref["midi"], float(ref["hop"])
    duration = len(ref_midi) * hop

    source: dict
    if text_file:
        lrc = parse_lrc(text_file.read_text(encoding="utf-8"))
        source = {"kind": "arquivo", "file": text_file.name}
    else:
        artist = artist or meta.get("artist")
        title = title or meta.get("title")
        query = None if (artist and title) else guess_query(meta.get("source", ""))
        live = bool(re.search(r"ao.?vivo|live", meta.get("source", "") + (title or ""), re.I))
        hit = search_lrclib(artist, title, query, duration, live)
        if hit:
            lrc = parse_lrc(hit.get("syncedLyrics") or hit.get("plainLyrics"))
            source = {"kind": "lrclib", "id": hit["id"], "artist": hit["artistName"],
                      "title": hit["trackName"], "album": hit.get("albumName"),
                      "duration": hit.get("duration"), "synced": bool(hit.get("syncedLyrics"))}
            if not meta.get("name_locked"):          # nome escolhido no app (Renomear) fica
                meta["artist"], meta["title"] = hit["artistName"], hit["trackName"]
        else:
            # Sem letra no LRCLIB: a musica inteira vira lacuna e e transcrita
            lrc = []
            source = {"kind": "transcrita", "artist": artist or "", "title": title or meta.get("title", "")}

    vocals = pkg / "vocals.wav"
    lines = build_lines(lrc)
    if text_file:
        for l in lines:
            l.origin = "arquivo"
    method = align(vocals, lines, device) if lines else "sem letra de fonte"
    cov_before = coverage(lines, ref_midi, hop)
    fill = {"gaps": 0, "segments": 0, "accepted": 0, "rejected": []}
    if not no_fill:
        gaps = voiced_gaps(lines, ref_midi, hop)
        try:
            new, fill = transcribe_gaps(vocals, gaps, guess_language(lines), device)
            new = refine_transcribed(vocals, new, device, fill)
            lines = sorted(lines + new, key=lambda l: l.start)
        except Exception as e:      # sem Whisper ou sem GPU: fica a letra da fonte
            if not lines:
                raise
            fill = {"gaps": len(gaps), "segments": 0, "accepted": 0, "rejected": [],
                    "error": f"transcricao falhou: {e}"[:200]}
    if not lines:
        raise RuntimeError("nenhuma letra: LRCLIB nao tem a musica e a transcricao nao achou palavras")
    check = verify(lines, ref_midi, hop)
    check["method"] = method
    after = voiced_gaps(lines, ref_midi, hop)
    check["completeness"] = {
        "coverage_before": round(cov_before, 3),
        "coverage": round(coverage(lines, ref_midi, hop), 3),
        "transcribed_lines": sum(1 for l in lines if l.origin == "transcrita"),
        "fill": fill,
        # voz que continua sem letra (vocalize, coro sem palavra, instrumento
        # vazando na trilha da voz, ou trecho que o Whisper nao entendeu)
        "gaps_left": [[round(a, 1), round(b, 1)] for a, b in after],
        "gaps_left_s": round(sum(b - a for a, b in after), 1),
    }

    out = {
        "version": LYRICS_VERSION,
        "source": source,
        "check": check,
        "lines": [{
            "start": round(l.start, 3), "end": round(l.end, 3), "text": l.text,
            "lrc_start": l.lrc_start, "ok": not l.flags, "flags": l.flags, "origin": l.origin,
            "words": [{"t": round(w.start, 3), "e": round(w.end, 3), "w": w.text,
                       "score": round(w.score, 3), "voiced": round(w.voiced, 2)} for w in l.words],
        } for l in lines],
    }
    (pkg / "lyrics.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    meta["lyrics"] = {"source": source["kind"], "version": LYRICS_VERSION,
                      "coverage": check["completeness"]["coverage"],
                      "gaps_left_s": check["completeness"]["gaps_left_s"],
                      "transcribed_lines": check["completeness"]["transcribed_lines"]}
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def report(out: dict) -> str:
    c = out["check"]
    s = out["source"]
    pct = lambda a, b: f"{100 * a / b:.0f}%" if b else "-"
    lines = [
        f"letra: {s.get('artist', '')} - {s.get('title', s.get('file', ''))}  [{s['kind']}]",
        f"linhas confiaveis : {c['lines_ok']}/{c['lines']} ({pct(c['lines_ok'], c['lines'])})",
        f"palavras confiantes: {pct(c['words_confident'], c['words'])}   "
        f"sobre voz: {pct(c['words_on_voice'], c['words'])}",
        f"atraso LRCLIB -> esta gravacao: {c['lrclib_offset_s']:+.2f}s "
        f"({c['lrclib_lines_compared']} linhas comparadas)",
        f"metodo: {c.get('method')}",
    ]
    k = c.get("completeness")
    if k:
        lines.append(f"voz com letra: {k['coverage_before']*100:.0f}% so com a fonte -> {k['coverage']*100:.0f}% "
                     f"({k['transcribed_lines']} linhas transcritas, {k['fill'].get('accepted', 0)} trechos aceitos, "
                     f"{len(k['fill'].get('rejected', []))} recusados)")
        for r in k["fill"].get("rejected", []):
            lines.append(f"  recusado {r['t']:7.1f}s  {r['text'][:40]:40s}  ({r['why']})")
        if k["gaps_left"]:
            lines.append(f"voz ainda sem letra: {k['gaps_left_s']:.0f}s em {len(k['gaps_left'])} trecho(s): "
                         + ", ".join(f"{a:.0f}-{b:.0f}s" for a, b in k["gaps_left"][:8]))
    if c.get("onset_median_aligned_s") is not None:
        lines.append(
            f"distancia mediana ate a entrada da voz: alinhado {c['onset_median_aligned_s']*1000:.0f} ms"
            + (f", LRCLIB {c['onset_median_lrclib_s']*1000:.0f} ms" if c.get("onset_median_lrclib_s") is not None else "")
            + f"  ({c['onset_lines_checked']} linhas)")
    if c["lines"] and c["lines_ok"] / c["lines"] < 0.5:
        lines.append("ATENCAO: menos da metade das linhas confere. A letra provavelmente "
                     "e de outra musica ou outra versao. Confira com --artist/--title ou --text.")
    bad = [l for l in out["lines"] if not l["ok"] and l.get("origin") != "transcrita"]
    if bad:
        lines.append("linhas duvidosas:")
        for l in bad:
            lines.append(f"  {l['start']:7.2f}s  {l['text'][:48]:48s}  {'; '.join(l['flags'])}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Letra sincronizada por palavra")
    ap.add_argument("prepared", type=Path)
    ap.add_argument("--artist")
    ap.add_argument("--title")
    ap.add_argument("--text", type=Path, help="letra em .txt ou .lrc, sem consultar a internet")
    ap.add_argument("--device", default="cuda")
    ap.add_argument("--no-fill", action="store_true", help="nao transcreve os trechos sem letra")
    args = ap.parse_args()
    out = prepare_lyrics(args.prepared, args.artist, args.title, args.text, args.device, args.no_fill)
    print(report(out))
    print(f"\nsalvo em {args.prepared / 'lyrics.json'}")


if __name__ == "__main__":
    main()
