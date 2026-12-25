"""Tira a musica do que o microfone ouviu, para a nota usar so a voz.

Para a festa em que a caixa de som nao manda nada de volta ao computador: ela toca a
musica e a voz juntas, e o microfone do notebook ouve tudo pelo ar. O programa sabe,
amostra por amostra, o que mandou tocar (Player com tap=True). Com isso:

  1. atraso: a propria musica diz quanto demora a voltar pelo microfone (placa, caixa,
     ar e ate Bluetooth), entao a voz entra no tempo certo sem calibrar nada;
  2. filtro: como a caixa e a sala mudam a musica, refeito ao longo dela, e subtrai;
  3. o que sobra da musica e abafado, frequencia por frequencia;
  4. trecho em que quase tudo era musica: ninguem cantava ali.

Sao duas contas. Durante a musica, so com o que ja passou (push), para a barra e a nota
ao vivo. No fim, com a gravacao inteira (arrays), que e a que vale. Se a musica nao
aparece no microfone, nao ha o que descontar: vale o microfone cru, como sempre foi.

Nada aqui roda no callback de audio, e nada segura o interpretador por muito tempo: a
conta do filtro e feita com FFT curta, nao com solve_toeplitz (17 ms de uma vez, medidos
em 24/12/2026, que o callback de 10 ms ouviria como estalo).
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy import fft as sfft
from scipy.signal import firwin, lfilter, resample_poly

from . import paths  # noqa: F401  (coloca shared/ no sys.path)
import yin

from .realtime import CONF_MIN, window_for

BASE_SR = 16000        # a conta roda perto desta taxa: a voz que interessa cabe nela
MAX_DELAY_S = 1.2      # procura a musica ate aqui (caixa Bluetooth passa de 0,2 s)
EARLY_S = 0.02         # folga do filtro antes do som direto
ECHO_S = 0.25          # quanto do eco da sala o filtro aprende
SIDE_S = 0.10          # o mesmo para a diferenca entre os lados
CLEAR, CHANCE = 0.035, 6.5      # pico do atraso: o minimo, e quantas vezes acima do que o acaso daria
SAME_S = 0.003         # dois atrasos medidos a menos que isto um do outro sao o mesmo
WIN, LEFT_TAPS = 1024, 10
FLOOR_DB = 16.0        # voz a mais de 16 dB abaixo da musica conta como silencio
OVER = 3.0             # quantas vezes a sobra tipica da musica e retirada
ALONE_DB = 10.0        # musica 10 dB acima de tudo o mais, por 2 s: ninguem cantava
LIVE_FROM_S = 2.5      # musica ouvida antes da primeira tentativa de achar o atraso
GIVE_UP_S = 20.0       # sem achar ate aqui: a tela segue com o microfone cru
FIT_S = 12.0           # no fim, um filtro para cada janela destas, com meia de sobreposicao
_HANN = np.hanning(WIN + 1)[:-1]
# no fim a musica ja parou: a conta usa mais de um nucleo, para a nota sair logo
WORKERS = max(1, min(4, (os.cpu_count() or 2) // 2))


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)) + 1e-20)) if len(x) else 1e-10


def solve(r: np.ndarray, p: np.ndarray, tol: float = 1e-3, steps: int = 60) -> np.ndarray:
    """h em T(r) h = p, T simetrica de Toeplitz: gradiente conjugado com FFT."""
    k = len(r)
    n = sfft.next_fast_len(2 * k, real=True)
    c = np.zeros(n)
    c[:k], c[n - k + 1:] = r, r[:0:-1]
    big = sfft.rfft(c)
    w = np.arange(k) / k                                     # precondicionador circulante de T. Chan
    near = np.maximum(sfft.rfft((1 - w) * r + w * np.concatenate([r[:1], r[:0:-1]])).real, 1e-3 * r[0])
    x, res = np.zeros(k), p.copy()
    z = sfft.irfft(sfft.rfft(res) / near, k)
    d, rz, stop = z, float(res @ z), tol * float(np.sqrt(p @ p)) + 1e-30
    for _ in range(steps):
        q = sfft.irfft(big * sfft.rfft(d, n), n)[:k]
        dq = float(d @ q)
        if dq <= 0:
            break
        a = rz / dq
        x = x + a * d
        res = res - a * q
        if float(np.sqrt(res @ res)) < stop:
            break
        z = sfft.irfft(sfft.rfft(res) / near, k)
        rz, old = float(res @ z), rz
        d = z + (rz / old) * d
    return x


def _corr(target: np.ndarray, ref: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    """Autocorrelacao da musica e correlacao dela com o alvo. ref tem k amostras antes do
    trecho de target, para o eco do que tocou pouco antes tambem contar."""
    n = sfft.next_fast_len(len(ref) + k, real=True)
    f = np.conj(sfft.rfft(ref, n))
    now = ref.copy()
    now[:k] = 0
    late = np.concatenate([np.zeros(k), target])
    return sfft.irfft(sfft.rfft(now, n) * f, n)[:k], sfft.irfft(sfft.rfft(late, n) * f, n)[:k]


def _through(ref: np.ndarray, h: np.ndarray) -> np.ndarray:
    """A musica como chega ao microfone; ref tem len(h) amostras antes do trecho."""
    k, n = len(h), sfft.next_fast_len(len(ref) + len(h), real=True)
    return sfft.irfft(sfft.rfft(ref, n) * sfft.rfft(h, n), n)[k:len(ref)]


class Unmixer:
    """Um por musica. push() na thread da nota; arrays() depois do fim."""

    def __init__(self, sr: int, hop: int, comp_s: float, seconds: float = 240.0,
                 gate: float | None = None) -> None:
        self.sr, self.hop, self.comp_s = sr, hop, comp_s
        self.gate = yin.RMS_GATE if gate is None else gate      # so para o microfone cru
        q = max(1, round(sr / BASE_SR))
        while hop % q:
            q -= 1
        self.q, self.fs, self.step = q, sr / q, hop // q
        self._b = firwin(2 * LEFT_TAPS * q + 1, 1.0 / q, window=("kaiser", 5.0)) if q > 1 else np.ones(1)
        self._zi = np.zeros((len(self._b) - 1, 3))
        self._fir_late = LEFT_TAPS if q > 1 else 0               # atraso do filtro acima, em amostras
        self._tape = np.zeros((int((seconds + 10) * self.fs), 3), np.float32)    # microfone, soma e diferenca dos lados
        self._n = 0
        self._hot = 0                      # amostras estouradas
        self._k = int(ECHO_S * self.fs)
        self._early = int(EARLY_S * self.fs)
        self._d: float | None = None       # atraso da musica no microfone, em amostras
        self._side = 0.0                   # +1 so o lado esquerdo, -1 so o direito, 0 os dois
        self._raw = False                  # desistiu de achar a musica: microfone cru
        self._out = 0                      # amostras ja entregues
        self._next = int(LIVE_FROM_S * self.fs)
        self._looks, self._seen = 0, None  # segundos desde que procurou, e o que viu
        self.report: dict = {"found": False}

    # ---- fita -------------------------------------------------------------

    def _store(self, block: np.ndarray) -> None:
        x = np.empty((len(block), 3))
        x[:, 0] = block[:, 0]
        x[:, 1] = block[:, 1:].mean(axis=1)
        x[:, 2] = (block[:, 1] - block[:, 2]) * 0.5 if block.shape[1] > 2 else 0.0
        self._hot += int(np.count_nonzero(np.abs(block[:, 0]) >= 0.985))
        if self.q > 1:
            x, self._zi = lfilter(self._b, 1.0, x, axis=0, zi=self._zi)
        x = x[::self.q]
        if self._n + len(x) > len(self._tape):
            self._tape = np.concatenate([self._tape, np.zeros_like(self._tape)])
        self._tape[self._n:self._n + len(x)] = x
        self._n += len(x)

    def _cut(self, a: int, b: int, col: int) -> np.ndarray:
        """Trecho [a, b) da fita; antes do comeco e depois do fim, silencio."""
        out = np.zeros(b - a)
        i, j = max(a, 0), min(b, self._n)
        if j > i:
            out[i - a:j - a] = self._tape[i:j, col]
        return out

    def _ref(self, a: int, b: int) -> np.ndarray:
        x = self._cut(a, b, 1)
        return x + self._side * self._cut(a, b, 2) if self._side else x

    # ---- atraso -----------------------------------------------------------

    def _delay(self, a: int, b: int, side: float, lo: int = 0, hi: int | None = None) -> tuple[float, float]:
        """Atraso da musica no trecho [a, b), em amostras, e o quanto o pico e claro (0:
        a musica nao esta no microfone, ou nao da para dizer)."""
        far = int(MAX_DELAY_S * self.fs)
        hi = far if hi is None else min(hi, far)
        x = self._cut(a - far, b, 1)
        if side:
            x = x + side * self._cut(a - far, b, 2)
        if _rms(x) < 1e-4:
            return 0.0, 0.0
        y = np.concatenate([np.zeros(far), self._cut(a, b, 0)])
        n = sfft.next_fast_len(len(x) + far, real=True)
        f = sfft.rfft(y, n) * np.conj(sfft.rfft(x, n))
        i, j = int(200 * n / self.fs), int(5000 * n / self.fs)
        # cada frequencia vale quase o mesmo, menos as que nao tem som nenhum
        g, m = np.zeros_like(f), np.abs(f[i:j])
        g[i:j] = f[i:j] / (m + 0.05 * m.mean() + 1e-30)
        m = np.abs(g[i:j])
        c = sfft.irfft(g, n)[:far + 1] * n / (2.0 * m.sum() + 1e-30)      # 1 = copia perfeita
        luck = np.sqrt(0.5 * np.sum(m * m) * n / max(1, min(b, self._n) - a)) / (m.sum() + 1e-30)
        p = lo + int(np.argmax(c[lo:hi + 1]))
        top = float(c[p])
        # a caixa pode responder mais forte uns ms depois: vale a primeira chegada forte
        first = max(lo, p - int(0.01 * self.fs))
        p = first + int(np.argmax(c[first:p + 1] >= 0.6 * top))
        return float(p), top if top >= max(CLEAR, CHANCE * luck) else 0.0

    def _look(self, a: int, b: int) -> tuple[float, float] | None:
        """A musica neste trecho do microfone: (atraso, por qual lado ela sai), ou None."""
        best = max(((*self._delay(a, b, s), s) for s in (0.0, 1.0, -1.0)), key=lambda t: t[1])
        return (best[0], best[2]) if best[1] else None

    def _agree(self, one, two) -> bool:
        return one is not None and two is not None and abs(one[0] - two[0]) <= SAME_S * self.fs

    # ---- durante a musica --------------------------------------------------

    @property
    def _shift(self) -> int:
        """Quanto adiantar a voz para o relogio da nota, que conta com comp_s, bater."""
        return int(round(self._d - self.comp_s * self.fs)) + self._fir_late

    def _start(self, now: int) -> None:
        k = self._k
        self._r, self._p = np.zeros(k), np.zeros(k)
        self._fed = max(0, now - int(FIT_S * self.fs))
        self._fit(now)
        self._nfft = sfft.next_fast_len(k + 4 * self.step + WIN, real=True)
        self._H = sfft.rfft(self._h, self._nfft)
        # a sobra tipica, ja pelo que passou
        a = max(0, now - int(6 * self.fs))
        est = self._music(a, now)
        e = self._cut(a, now, 0) - est
        self._ratios = [self._ratio(e, est, 5 * self.step)] if len(e) > WIN else [np.full((1, WIN // 2 + 1), 1.0)]
        self._level = _rms(est)
        self._learnt()
        self._a = max(0, self._out + self._shift - WIN)          # proximo quadro
        self._a0 = self._a
        self._ola = np.zeros(WIN)
        self._voice = np.zeros(0)                                # voz pronta, a partir de _a0

    def _fit(self, now: int) -> None:
        sec, k = int(self.fs), self._k
        lag = int(self._d) - self._early
        while self._fed + sec <= now:
            a, b = self._fed, self._fed + sec
            r, p = _corr(self._cut(a, b, 0), self._ref(a - lag - k, b - lag), k)
            self._r, self._p = 0.97 * self._r + r, 0.97 * self._p + p
            self._fed = b
        r = self._r.copy()
        r[0] = r[0] * (1 + 1e-3) + 1e-9
        self._h = solve(r, self._p)

    def _music(self, a: int, b: int) -> np.ndarray:
        lag = int(self._d) - self._early
        return _through(self._ref(a - lag - self._k, b - lag), self._h)

    @staticmethod
    def _ratio(e: np.ndarray, est: np.ndarray, hop: int) -> np.ndarray:
        view = np.lib.stride_tricks.sliding_window_view
        E = np.abs(sfft.rfft(view(e, WIN)[::hop] * _HANN, axis=1)) ** 2
        Q = np.abs(sfft.rfft(view(est, WIN)[::hop] * _HANN, axis=1)) ** 2
        return (E / (Q + 1e-12)).astype(np.float32)

    def _learnt(self) -> None:
        r = np.concatenate(self._ratios)[-400:]
        self._ratios = [r]
        self._left = OVER * np.partition(r, len(r) // 4, axis=0)[len(r) // 4]
        self._gain = yin.RMS_GATE / (10 ** (-FLOOR_DB / 20) * self._level)

    def _advance(self) -> None:
        """Desconta e abafa o que chegou, quadro a quadro."""
        lag = int(self._d) - self._early
        while self._a + WIN <= self._n:
            a, b = self._a, self._a + WIN
            x = sfft.rfft(self._ref(a - lag - self._k, b - lag), self._nfft)
            est = sfft.irfft(x * self._H, self._nfft)[self._k:self._k + WIN]
            e = self._cut(a, b, 0) - est
            E, Q = sfft.rfft(e * _HANN), sfft.rfft(est * _HANN)
            pe, pq = np.abs(E) ** 2, np.abs(Q) ** 2 + 1e-12
            G = np.sqrt(np.clip(1.0 - self._left * pq / (pe + 1e-12), 0.0, 1.0))
            self._ola += sfft.irfft(E * G, WIN) * _HANN
            self._voice = np.concatenate([self._voice, self._ola[:self.step] * (self._gain * self.step / np.sum(_HANN ** 2))])
            self._ola = np.concatenate([self._ola[self.step:], np.zeros(self.step)])
            if (a // self.step) % 5 == 0:
                self._ratios.append((pe / pq).astype(np.float32)[None])
            self._a += self.step

    def push(self, block: np.ndarray) -> np.ndarray:
        """Entra o microfone e o que tocou; sai a voz ate onde da para saber. No total sai
        tanto quanto entrou, uns 70 ms depois."""
        self._store(block)
        if self._n >= self._next:
            self._next = self._n + int(self.fs)
            self._second()
        if self._d is None:
            self._out = self._n
            return block[:, 0].copy() if self._raw else np.zeros(len(block), np.float32)
        self._advance()
        ctx = 2 * LEFT_TAPS
        a = self._out + self._shift - self._a0                   # em _voice
        m = (len(self._voice) - ctx - a) // self.step * self.step
        if m <= 0:
            return np.zeros(0, np.float32)
        z = np.zeros(m + 2 * ctx)
        i = max(0, a - ctx)
        z[i - (a - ctx):] = self._voice[i:a + m + ctx]
        self._out += m
        drop = max(0, a - ctx)                                    # o que ja saiu nao precisa ficar
        self._voice, self._a0 = self._voice[drop:], self._a0 + drop
        out = resample_poly(z, self.q, 1, window=self._b) if self.q > 1 else z
        return np.clip(out[ctx * self.q:(ctx + m) * self.q], -0.99, 0.99).astype(np.float32)

    def _second(self) -> None:
        """Uma vez por segundo de musica."""
        self._looks += 1
        if self._d is None or self._looks >= 5:                  # o aparelho pode ter voltado com outro atraso
            seen, self._seen = self._seen, self._look(max(0, self._n - int(8 * self.fs)), self._n)
            known = self._d is not None and (self._seen is None or self._agree(self._seen, (self._d, 0)))
            self._looks = 0 if known else 5
            # duas vezes seguidas no mesmo lugar: uma so pode ser voz e musica na mesma nota
            if not known and self._agree(self._seen, seen):
                self._d, self._side = self._seen
                self._start(self._n)
                return
        if self._d is None:
            self._raw = self._n > GIVE_UP_S * self.fs
            return
        self._fit(self._n)
        self._H = sfft.rfft(self._h, self._nfft)
        now = _rms(self._music(self._n - int(self.fs), self._n))
        self._level = max(np.sqrt(0.95 * self._level ** 2 + 0.05 * now ** 2), 1e-9)
        self._learnt()

    def flush(self) -> np.ndarray:
        """A musica acabou: solta o que ainda estava em conta."""
        n = self._n
        tail = [self.push(np.zeros((self.hop, 3), np.float32))
                for _ in range((WIN + 4 * LEFT_TAPS + max(0, self._shift if self._d is not None else 0)) // self.step + 1)]
        self._n = n                                               # o silencio emprestado nao e gravacao
        return np.concatenate(tail)

    # ---- no fim ------------------------------------------------------------

    def _times(self) -> tuple[np.ndarray, np.ndarray]:
        """Atraso ao longo da musica: (instante do meio, atraso), so onde o pico e claro."""
        w, at, late = int(8 * self.fs), [], []
        d0 = self._d
        for a in range(0, max(1, self._n - w), w // 2):
            near = int(0.06 * self.fs)
            d, c = self._delay(a, min(self._n, a + w), self._side, max(0, int(d0) - near), int(d0) + near)
            if c:
                at.append(a + w / 2)
                late.append(d)
        return np.array(at), np.array(late)

    def _found(self) -> bool:
        """A musica esta mesmo na gravacao? Tem de aparecer no mesmo lugar varias vezes."""
        w = int(8 * self.fs)
        if self._d is None:                                      # ao vivo nao achou: procura em toda a musica
            seen = None
            for a in range(0, max(1, self._n - w), w):
                now = self._look(a, min(self._n, a + w))
                if self._agree(now, seen):
                    self._d, self._side = now
                    break
                seen = now or seen
        if self._d is None:
            return False
        self._at, self._late = self._times()
        steady = np.abs(np.diff(self._late)) <= SAME_S * self.fs
        return len(self._late) > 0 and (len(steady) == 0 or steady.mean() >= 0.5)

    def _estimate(self) -> np.ndarray:
        """A musica dentro da gravacao, um filtro por janela de FIT_S."""
        at, late = self._at, self._late
        # relogios diferentes (caixa Bluetooth, placa USB): o atraso anda um pouco por segundo
        i, j = np.triu_indices(len(at), 1)
        ok = (at[j] - at[i] > 8 * self.fs) & (at[j] - at[i] < 45 * self.fs)
        drift = float(np.median((late[j] - late[i])[ok] / (at[j] - at[i])[ok])) if ok.sum() >= 6 else 0.0
        if abs(drift) < 3e-6:
            drift = 0.0
        self._d = float(np.median(late))
        n, w, k, ks = self._n, int(FIT_S * self.fs), self._k, int(SIDE_S * self.fs)
        half, est, weight = w // 2, np.zeros(n), np.zeros(n)
        taper = np.hanning(w + 2)[1:-1] + 1e-3

        def one(s: int):
            a, b = max(0, s), min(n, s + w)
            if b - a < self.fs:
                return None
            here = late[np.abs(at - (a + b) / 2) <= w * 0.75]
            lag = int(np.median(here)) if len(here) else int(late[np.argmin(np.abs(at - (a + b) / 2))])
            lag -= self._early
            y = self._cut(a - k, b, 0)
            main = self._slow(a - lag - k, b - lag, 1, drift, (a + b) / 2)
            side = self._slow(a - lag - k, b - lag, 2, drift, (a + b) / 2)
            main = main + self._side * side
            if _rms(main) < 1e-5:
                return None
            by_main = self._fitter(main, k)
            m = by_main(y)
            if _rms(side) > 0.02 * _rms(main):
                by_side = self._fitter(side, ks)
                for _ in range(2):
                    d = by_side(y - m)
                    m = by_main(y - d)
                m = m + d
            return a, b, m[k:], taper[a - s:a - s + b - a]
        with ThreadPoolExecutor(WORKERS) as pool:
            for got in pool.map(one, range(-half, n, half)):
                if got:
                    a, b, m, t = got
                    est[a:b] += t * m
                    weight[a:b] += t
        return est / np.maximum(weight, 1e-9)

    @staticmethod
    def _fitter(ref: np.ndarray, k: int):
        """Funcao que devolve a parte de y que um filtro de k amostras tira de ref.
        Autocorrelacao do trecho inteiro, de proposito: a de um pedaco contra o anterior
        pode nao ter solucao estavel, e no fim de uma musica a conta explodia (24/12/2026)."""
        n = sfft.next_fast_len(len(ref) + k, real=True)
        f = sfft.rfft(ref, n)
        r = sfft.irfft(np.abs(f) ** 2, n)[:k]
        r[0] = r[0] * (1 + 1e-3) + 1e-9

        def part(y: np.ndarray) -> np.ndarray:
            p = sfft.irfft(sfft.rfft(y, n) * np.conj(f), n)[:k]
            return sfft.irfft(f * sfft.rfft(solve(r, p), n), n)[:len(ref)]
        return part

    def _slow(self, a: int, b: int, col: int, drift: float, mid: float) -> np.ndarray:
        if not drift:
            return self._cut(a, b, col)
        up = resample_poly(self._cut(a - 8, b + 8, col), 4, 1)
        t = np.arange(a, b, dtype=np.float64)
        return np.interp((t - drift * (t - mid) - (a - 8)) * 4, np.arange(len(up)), up)

    def _clean(self, e: np.ndarray, est: np.ndarray) -> np.ndarray:
        """Abafa a sobra da musica. Trechos de 30 s, para acompanhar volume mexido."""
        n, st = len(e), self.step
        pad = np.zeros(WIN)
        e, est = (np.concatenate([pad, v, pad]) for v in (e, est))
        view = np.lib.stride_tricks.sliding_window_view
        fe, fq = view(e, WIN)[::st], view(est, WIN)[::st]
        out, lot = np.zeros(len(e) + WIN), 3000
        cuts = list(range(0, max(1, len(fe) - lot // 2), lot)) + [len(fe)]
        for i, j in zip(cuts, cuts[1:]):
            E = sfft.rfft(fe[i:j] * _HANN, axis=1)
            pe = np.abs(E) ** 2
            pq = np.abs(sfft.rfft(fq[i:j] * _HANN, axis=1)) ** 2 + 1e-12
            r = pe[::4] / pq[::4]
            left = OVER * np.partition(r, len(r) // 4, axis=0)[len(r) // 4]
            E *= np.sqrt(np.clip(1.0 - left * pq / (pe + 1e-12), 0.0, 1.0))
            z = sfft.irfft(E, WIN, axis=1) * _HANN
            for t, f in enumerate(z, i):
                out[t * st:t * st + WIN] += f
        return out[WIN:WIN + n] * (st / np.sum(_HANN ** 2))

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        """(altura, volume) a cada 10 ms, na mesma grade do detector ao vivo."""
        n = self._n
        if not self._found():
            y = self._cut(0, n, 0)
            # encerrada logo no comeco, nao da para dizer se a caixa chega ou nao
            self.report = {"found": False, "short": n < GIVE_UP_S * self.fs}
            x = resample_poly(y, self.q, 1) if self.q > 1 else y
            return contour(np.clip(x, -0.99, 0.99).astype(np.float32), self.sr, self.hop, self.gate)
        est = self._estimate()
        y = self._cut(0, n, 0)
        e = y - est
        level = _rms(est)
        voice = self._clean(e, est) * yin.RMS_GATE / (10 ** (-FLOOR_DB / 20) * level)
        s = self._shift
        voice = voice[s:] if s > 0 else np.concatenate([np.zeros(-s), voice])
        x = resample_poly(voice, self.q, 1) if self.q > 1 else voice
        midi, rms = contour(np.clip(x, -0.99, 0.99).astype(np.float32), self.sr, self.hop, yin.RMS_GATE)
        # onde o desconto tirou quase tudo, em 2 s, ninguem estava cantando
        two, m = np.ones(200), n // self.step
        power = lambda v: np.convolve((v[:m * self.step] ** 2).reshape(m, -1).sum(axis=1), two, "same") + 1e-9
        if m:
            alone = 10 * np.log10(power(est) / power(e)) > ALONE_DB
            mid = np.arange(len(midi)) + (s + 0.5 * window_for(self.sr) / self.q) / self.step
            midi = np.where(alone[np.clip(np.round(mid).astype(int), 0, m - 1)], np.nan, midi)
        self.report = {"found": True, "delay_ms": round(self._d / self.fs * 1000, 1),
                       "removed_db": round(20 * float(np.log10(_rms(y) / _rms(e))), 1),
                       "clipped": round(self._hot / max(1, n * self.q), 5), "side": int(self._side)}
        return midi, rms


def contour(x: np.ndarray, sr: int, hop: int, gate: float, lot: int = 400) -> tuple[np.ndarray, np.ndarray]:
    """yin.detect em todos os quadros de uma vez: mesmas contas, em bloco (conferido:
    diferenca de 1e-13 semitom). No fim da musica o laco quadro a quadro demoraria."""
    W = window_for(sr)
    n = (len(x) - W) // hop + 1
    if n <= 0:
        return np.zeros(0), np.zeros(0)
    F = np.lib.stride_tricks.sliding_window_view(x, W)[::hop][:n]
    a, b = max(2, int(sr / yin.F_MAX)), min(int(sr / yin.F_MIN) + 1, W // 2)
    w = W - b
    nf, N = sfft.next_fast_len(W, real=True), W * yin._PAD
    df, taper = sr / N, np.hanning(W)
    midi, rms = np.full(n, np.nan), np.zeros(n)
    tau = np.arange(b)

    def one(i: int) -> None:
        X = F[i:i + lot].astype(np.float64)
        r = np.sqrt(np.mean(X ** 2, axis=1))
        rms[i:i + lot] = r
        loud = np.flatnonzero(r >= gate)
        if not loud.size:
            return
        X = X[loud]
        cs = np.concatenate([np.zeros((len(X), 1)), np.cumsum(X * X, axis=1)], axis=1)
        cross = sfft.irfft(sfft.rfft(X, nf, axis=1) * np.conj(sfft.rfft(X[:, :w], nf, axis=1)), nf, axis=1)[:, :b]
        d = cs[:, [w]] + cs[:, tau + w] - cs[:, tau] - 2.0 * cross
        dp = np.ones_like(d)
        with np.errstate(divide="ignore", invalid="ignore"):
            dp[:, 1:] = d[:, 1:] * tau[1:] / np.cumsum(d[:, 1:], axis=1)
        dp[~np.isfinite(dp)] = 1.0
        under = dp[:, a:b] < yin.THRESHOLD
        has, start = under.any(axis=1), under.argmax(axis=1) + a
        up = np.concatenate([dp[:, 1:] >= dp[:, :-1], np.ones((len(X), 1), bool)], axis=1) & (tau >= start[:, None])
        t = np.where(has, up.argmax(axis=1), dp[:, a:b].argmin(axis=1) + a)
        row = np.arange(len(X))
        v = dp[row, t]
        ok = has | (v <= 0.6)
        inside = (t > 0) & (t < b - 1)
        p, c = dp[row, np.maximum(t - 1, 0)], dp[row, np.minimum(t + 1, b - 1)]
        den = 2.0 * (2.0 * v - p - c)
        with np.errstate(divide="ignore", invalid="ignore"):
            ref = t + np.where(inside & (np.abs(den) >= 1e-12), (p - c) / den, 0.0)
        ok &= ref > 0
        f0 = sr / np.where(ref > 0, ref, 1.0)
        ok &= (f0 >= yin.F_MIN) & (f0 <= yin.F_MAX) & (1.0 - v >= CONF_MIN)
        k = np.flatnonzero(ok)
        if not k.size:
            return
        S = np.abs(sfft.rfft(X[k] * taper, N, axis=1))
        f, m = f0[k], np.arange(len(k))
        best_f, best_m = f.copy(), np.zeros(len(k))
        for h in range(1, yin._MAX_HARM + 1):
            B = np.rint(f * h / df).astype(int)
            P = B - 2 + S[m[:, None], B[:, None] + np.arange(-2, 3)].argmax(axis=1)
            a0, a1, a2 = S[m, P - 1], S[m, P], S[m, P + 1]
            dn = a0 - 2 * a1 + a2
            with np.errstate(divide="ignore", invalid="ignore"):
                de = np.where(np.abs(dn) > 1e-12, 0.5 * (a0 - a2) / dn, 0.0)
            de = np.where(np.abs(de) > 1.0, 0.0, de)
            cand = (P + de) * df / h
            take = (a1 > best_m) & (cand > 0)
            best_m, best_f = np.where(take, a1, best_m), np.where(take, cand, best_f)
        f = np.where(np.abs(1200.0 * np.log2(best_f / f)) <= yin._REFINE_LIMIT, best_f, f)
        midi[i + loud[k]] = 69.0 + 12.0 * np.log2(f / 440.0)
    with ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(one, range(0, n, lot)))
    return midi, rms
