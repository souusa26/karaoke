"""Divisao de palavras em silabas para o preenchimento da letra na tela.

Portugues: regras da divisao silabica (encontros consonantais que ficam
juntos, digrafos ch/lh/nh/qu/gu, hiato x ditongo). Ingles: aproximado por
grupos de vogais, com "e" mudo no fim; a divisao exata depende de
dicionario, mas para o karaoke o que importa e o tempo de cada pedaco
cantado, nao a regra de hifenizacao.

split(word, lang) devolve os pedacos do texto como aparece na tela, sem
perder nenhum caractere: "".join(split(w)) == w. Pontuacao fica grudada na
silaba vizinha.

line_pieces() monta a linha da tela silaba por silaba: tempo de cada silaba
(medido pelo botao "Silabas" ou repartido na hora), quanto a nota e
segurada (traco depois da silaba), onde a melodia troca de nota dentro dela
(melisma) e onde da para respirar. Usado pelo app (tela da musica) e pelo
lyrics.py (no servidor). Modulo puro: so numpy.
"""
from __future__ import annotations

import re
import unicodedata

import numpy as np

_VOWELS = set("aeiou")
_GLIDES = set("iu")
_ONSET_PT = {"bl", "br", "cl", "cr", "dr", "fl", "fr", "gl", "gr", "pl", "pr", "tl", "tr", "vr",
             "ch", "lh", "nh", "qu", "gu"}
_ONSET_EN = {"bl", "br", "cl", "cr", "dr", "fl", "fr", "gl", "gr", "pl", "pr", "tr", "tw", "dw",
             "sc", "sk", "sl", "sm", "sn", "sp", "st", "sw", "th", "sh", "ch", "wh", "ph", "wr",
             "qu", "gu"}
_ONSET3_EN = {"str", "spr", "scr", "spl", "thr", "chr", "shr", "squ"}


def _base(c: str) -> str:
    s = unicodedata.normalize("NFKD", c.lower())
    s = "".join(x for x in s if not unicodedata.combining(x))
    return "c" if s == "ç" else s


def _accented(c: str) -> bool:
    return unicodedata.normalize("NFKD", c) != c and _base(c) in _VOWELS


def _nuclei(letters: list[str], raw: list[str], lang: str) -> list[list[int]]:
    """Indices (nas letras) de cada nucleo vocalico, em ordem."""
    n = len(letters)
    vowel = [False] * n
    for i, c in enumerate(letters):
        if c in _VOWELS:
            vowel[i] = True
        elif c == "y" and lang != "pt":
            # y e vogal depois de consoante ("my", "crying"); no comeco ou entre
            # vogais e consoante ("you", "beyond")
            vowel[i] = not (i == 0 or letters[i - 1] in _VOWELS)
    # u depois de q/g e antes de vogal faz parte da consoante (que, guerra, agua)
    for i in range(1, n - 1):
        if letters[i] == "u" and letters[i - 1] in "qg" and vowel[i + 1] and not _accented(raw[i]):
            vowel[i] = False
    groups: list[list[int]] = []
    i = 0
    while i < n:
        if not vowel[i]:
            i += 1
            continue
        g = [i]
        j = i + 1
        while j < n and vowel[j]:
            prev, cur = letters[j - 1], letters[j]
            if lang == "pt":
                # ditongo: segunda vogal e i/u atona (pai, meu), ou nasal ao/ae/oe;
                # hiato: vogal tonica ou duas vogais plenas (dia, poesia, rua)
                nasal = raw[j - 1] in "ãõÃÕ" and cur in "eo"
                glide = cur in _GLIDES and not _accented(raw[j]) and prev != cur
                if (glide or nasal) and len(g) < 2 + (1 if prev in _GLIDES else 0):
                    g.append(j)
                    j += 1
                    continue
                break
            # ingles: grupo de vogais = um nucleo (aproximado), menos y + vogal
            # (cry-ing) e o sufixo -ing depois de vogal (go-ing, be-ing)
            if prev == "y" or (cur == "i" and "".join(letters[j:]) in ("ing", "ings")):
                break
            g.append(j)
            j += 1
        groups.append(g)
        i = j
    if lang != "pt" and len(groups) > 1:
        last = groups[-1]
        word = "".join(letters)
        # "e" mudo no fim: love, time; "ed"/"es" sem som de silaba: loved, times
        syllabic_le = word.endswith("le") and letters[-3] not in _VOWELS
        if last == [n - 1] and letters[-1] == "e" and not syllabic_le and n >= 3:
            groups.pop()
        elif last == [n - 2] and letters[-2] == "e" and letters[-1] == "d" and letters[-3] not in "td":
            groups.pop()
        elif last == [n - 2] and letters[-2] == "e" and letters[-1] == "s" and letters[-3] not in "sxzgch":
            groups.pop()
    return groups


def split(word: str, lang: str | None = "pt") -> list[str]:
    lang = lang or "pt"
    pos = [i for i, c in enumerate(word) if c.isalpha()]
    if len(pos) < 2:
        return [word]
    raw = [word[i] for i in pos]
    letters = [_base(c) for c in raw]
    groups = _nuclei(letters, raw, lang)
    if len(groups) < 2:
        return [word]
    onset2 = _ONSET_PT if lang == "pt" else _ONSET_EN
    cuts = []                               # indice (nas letras) onde comeca cada silaba nova
    for a, b in zip(groups, groups[1:]):
        cons = letters[a[-1] + 1:b[0]]
        k = len(cons)
        if k == 0:
            take = 0
        elif k == 1:
            take = 1
        elif lang != "pt" and b == [len(letters) - 1] and letters[-1] == "e" and cons[-1] == "l":
            take = 2                         # consoante + le: lit-tle, ta-ble, can-dle
        elif lang != "pt" and k >= 3 and "".join(cons[-3:]) in _ONSET3_EN:
            take = 3
        elif "".join(cons[-2:]) in onset2:
            take = 2
        else:
            take = 1
        cuts.append(b[0] - take)
    # posicao no texto da tela; pontuacao antes da primeira letra fica na primeira silaba
    bounds = [0] + [pos[c] for c in cuts] + [len(word)]
    return [word[x:y] for x, y in zip(bounds, bounds[1:]) if y > x]


# ---- idioma, comecos de nota e linha da tela --------------------------------

_PT = {"que", "nao", "eu", "voce", "pra", "meu", "minha", "de", "com", "um", "uma", "e", "o", "a",
       "do", "da", "no", "na", "te", "se", "mais"}
_EN = {"the", "you", "i", "and", "my", "me", "is", "to", "it", "in", "of", "your", "that", "on",
       "for", "we", "be", "all"}


def guess_lang(text: str) -> str:
    """pt ou en pelas palavras mais comuns; na duvida, pt."""
    t = unicodedata.normalize("NFKD", text.lower())
    words = re.findall(r"[a-z']+", "".join(c for c in t if not unicodedata.combining(c)))
    en = sum(w in _EN for w in words)
    pt = sum(w in _PT for w in words)
    return "en" if en > pt else "pt"


SNAP_S = 0.15          # distancia maxima ate o comeco de nota para encaixar
MIN_S = 0.04           # silaba nunca menor que isto
PITCH_JUMP = 0.8       # semitons: mudanca de nota na melodia de referencia
HOLD_MIN_S = 0.6       # silaba com voz por isto ou mais ganha traco na tela
BREATH_S = 0.25        # silencio da voz entre palavras que vira marca de respiro
VOICE_END_S = 0.12     # silencio que encerra a nota de uma silaba
MARK_GAP = 0.15        # melisma: pedaco minimo do traco entre duas trocas de nota
MARKS_MAX = 4          # melisma: no maximo 5 pedacos no traco


def note_onsets(midi: np.ndarray, hop: float) -> np.ndarray:
    """Comecos de nota na voz de referencia: entrada de voz depois de 80 ms
    de silencio e mudanca de altura sustentada (mediana de 50 ms antes e
    depois). midi: NaN onde nao ha voz."""
    voiced = ~np.isnan(midi)
    out = []
    gap = int(round(0.08 / hop))
    silent = gap
    for i, v in enumerate(voiced):
        if v:
            if silent >= gap:
                out.append(i * hop)
            silent = 0
        else:
            silent += 1
    w = max(2, int(round(0.05 / hop)))
    n = len(midi)
    jump = np.zeros(n)
    for i in range(w, n - w):
        a, b = midi[i - w:i], midi[i:i + w]
        if np.isnan(a).any() or np.isnan(b).any():
            continue
        jump[i] = abs(float(np.median(b)) - float(np.median(a)))
    for i in range(1, n - 1):
        if jump[i] >= PITCH_JUMP and jump[i] >= jump[i - 1] and jump[i] > jump[i + 1]:
            out.append(i * hop)
    return np.array(sorted(out))


def snap(starts: list[float], end: float, onsets: np.ndarray) -> int:
    """Encaixa cada fronteira interna no comeco de nota mais proximo (ate
    SNAP_S). Mexe em starts; devolve quantas encaixaram."""
    n = 0
    for k in range(1, len(starts)):
        lo, hi = starts[k - 1] + MIN_S, end - MIN_S * (len(starts) - k)
        if len(onsets):
            near = onsets[(onsets > lo) & (onsets < hi)]
            if len(near):
                o = float(near[np.argmin(np.abs(near - starts[k]))])
                if abs(o - starts[k]) <= SNAP_S:
                    starts[k] = o
                    n += 1
        starts[k] = min(max(starts[k], lo), hi)
    return n


def spread(parts: list[str], t: float, e: float) -> list[float]:
    """Inicio de cada silaba repartindo a palavra pelo numero de letras."""
    weights = [max(1, sum(c.isalpha() for c in p)) for p in parts]
    dur = max(e - t, MIN_S * len(parts))
    starts, acc = [], 0
    for wgt in weights:
        starts.append(t + dur * acc / sum(weights))
        acc += wgt
    return starts


def _voiced_until(voiced: np.ndarray, hop: float, t: float, e: float) -> float:
    """Ate quando a voz continua a partir de t (para em VOICE_END_S de silencio)."""
    i, j = max(0, int(t / hop)), min(len(voiced), int(e / hop) + 1)
    gap = max(1, int(round(VOICE_END_S / hop)))
    last, silent = t, 0
    for k in range(i, j):
        if voiced[k]:
            last, silent = (k + 1) * hop, 0
        else:
            silent += 1
            if silent >= gap and last > t:
                break
    return min(e, last)


def _longest_silence(voiced: np.ndarray, hop: float, a: float, b: float) -> float:
    i, j = max(0, int(a / hop)), min(len(voiced), int(b / hop))
    best = run = 0
    for k in range(i, j):
        run = 0 if voiced[k] else run + 1
        best = max(best, run)
    return best * hop


def line_pieces(words: list[dict], lang: str, midi: np.ndarray | None = None,
                hop: float = 0.01, onsets: np.ndarray | None = None) -> list[dict]:
    """Linha da tela silaba por silaba.

    words: [{t, e, w, sy?}] (sy = silabas medidas: [[letras, inicio, fim]]).
    Devolve [{s, t, e, end, hold, marks, breath}]: s texto da silaba; end
    True na ultima silaba da palavra; hold segundos de voz da silaba (traco
    na tela a partir de HOLD_MIN_S); marks fracoes do traco onde a melodia
    troca de nota (melisma); breath respiro depois da palavra."""
    voiced = ~np.isnan(midi) if midi is not None else None
    if onsets is None:
        onsets = note_onsets(midi, hop) if midi is not None else np.array([])
    out: list[dict] = []
    for wi, w in enumerate(words):
        text, t, e = w["w"], float(w["t"]), float(w["e"])
        if w.get("sy"):
            parts, starts, ends = [], [], []
            c = 0
            for n, a, b in w["sy"]:
                parts.append(text[c:c + n])
                starts.append(float(a))
                ends.append(float(b))
                c += n
            if c < len(text):                     # sobra (texto mudou): vai na ultima
                parts[-1] += text[c:]
        else:
            parts = split(text, lang)
            starts = spread(parts, t, e)
            inner = onsets[(onsets > t + 0.08) & (onsets < e - 0.08)] if len(onsets) else []
            if len(parts) > 1 and len(inner) >= len(parts) - 1:
                # no canto cada silaba ataca uma nota: as primeiras trocas de
                # nota dentro da palavra sao os comecos das silabas (o melisma,
                # quando ha, costuma ficar na ultima, a segurada)
                starts = [t] + [float(o) for o in inner[:len(parts) - 1]]
            elif len(parts) > 1:
                snap(starts, e, onsets)
            ends = starts[1:] + [e]
        for k, (s, a, b) in enumerate(zip(parts, starts, ends)):
            hold, marks = 0.0, []
            if voiced is not None:
                vend = _voiced_until(voiced, hop, a, b)
                hold = max(0.0, vend - a)
                if hold >= HOLD_MIN_S:
                    # a silaba acaba quando a voz para: o traco nao anda no silencio
                    b = max(a + MIN_S, min(b, vend + 0.05))
                    inner = onsets[(onsets > a + 0.1) & (onsets < b - 0.1)] if len(onsets) else []
                    # trocas de nota muito juntas (vibrato) nao viram corte:
                    # cada pedaco do traco tem pelo menos MARK_GAP do total
                    for o in inner:
                        f = float((o - a) / (b - a))
                        if f >= MARK_GAP and f <= 1 - MARK_GAP and (not marks or f - marks[-1] >= MARK_GAP):
                            marks.append(round(f, 3))
                    marks = marks[:MARKS_MAX]
            out.append({"s": s, "t": round(a, 3), "e": round(max(b, a + MIN_S), 3), "end": k == len(parts) - 1,
                        "hold": round(hold, 2), "marks": marks, "breath": False})
        if voiced is not None and wi + 1 < len(words) and out:
            nxt = float(words[wi + 1]["t"])
            last = out[-1]
            if _longest_silence(voiced, hop, (last["t"] + last["e"]) / 2, nxt) >= BREATH_S:
                last["breath"] = True
    return out
