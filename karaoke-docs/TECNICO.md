# TECNICO.md

**Referência técnica completa.** Documenta cada módulo, cada algoritmo com as
fórmulas, o schema campo a campo, os formatos de arquivo e a justificativa de
cada constante. Destinado a quem precisa entender ou modificar o código, humano
ou modelo.

Para o contexto e o porquê das decisões de produto, ver `PROJETO.md`. Para as
regras de trabalho no projeto, ver `AGENTE.md`.

---

## 1. Fluxo de dados completo

### 1.1 Ingestão (uma vez por música, no servidor)

```
arquivo de origem (local ou baixado)
  │
  ├─ staging/                       cópia isolada, original nunca é tocado
  │
  ├─ ffprobe                        valida, extrai duração, codec, bitrate, tags
  │
  ├─ ffmpeg                         canonical.wav: 44100 Hz, 2 canais, pcm_s16le
  │
  ├─ SHA-256 do PCM                 content_hash, pulando os 44 bytes do RIFF
  │
  ├─ fpcalc (Chromaprint)           fingerprint acústico          [opcional]
  ├─ AcoustID + MusicBrainz         título, artista, mbid         [opcional]
  │
  ├─ Demucs --two-stems=vocals      vocals.wav + no_vocals.wav
  │     └─ no_vocals.wav  →  instrumental.wav
  │     └─ vocals.wav     →  guia vocal e fonte da referência
  │
  ├─ CREPE sobre vocals.wav         F0 a cada 10 ms + periodicidade
  │     └─ hz_to_midi               contorno em MIDI fracionário
  │     └─ RMS por quadro           envelope de energia
  │     └─ segment_notes            notes.json
  │
  ├─ LRCLIB / WhisperX              letra sincronizada            [não implementado]
  └─ Cover Art Archive + Pillow     banner                        [não implementado]
```

### 1.2 Performance (toda vez que alguém canta, no cliente)

```
instrumental.wav ──► placa de som ──► fone ──► ouvido
                          │
                     clock mestre
                          │
reference.npz ───────► comparação em tempo real ──► barras na tela
notes.json

microfone ──► callback ──► fila ──► StreamingPitch ──► YIN ──► (t, f0, conf, rms)
                                                                     │
                                                              midi + rms
                                                                     │
fim da música ──────────────────────────────────► score_performance
                                                                     │
                                            ScoreBreakdown + contorno bruto
                                                                     │
                                                   servidor: nota oficial + ranking
```

---

## 2. Estruturas de dados fundamentais

Definidas em `scoring.py`. Usadas por todos os módulos.

### 2.1 `PitchTrack`

Contorno de altura amostrado em grade regular.

```python
@dataclass
class PitchTrack:
    hop: float          # segundos entre quadros. Sempre 0.01
    midi: np.ndarray    # float. NaN onde não vozeado
    rms: np.ndarray     # float. Amplitude linear
    t0: float = 0.0     # instante do primeiro quadro
```

| Método | Devolve |
|---|---|
| `times()` | `t0 + arange(n) * hop` |
| `voiced()` | máscara booleana, `~isnan(midi)` |
| `shifted(dt)` | nova trilha com `t0 + dt`, compartilhando os arrays |

`shifted` não copia os arrays. Isso é intencional e seguro porque nenhum código
modifica `midi` ou `rms` no lugar.

**Por que NaN e não zero:** zero é uma altura MIDI válida (C-1, cerca de 8 Hz).
Usar zero como sentinela cria notas fantasma na região grave.

**Por que MIDI e não Hz:** mediana, desvio padrão e distância só fazem sentido
em escala logarítmica. Um semitom vale sempre 1.0 em MIDI, mas vale 6 Hz no
grave e 50 Hz no agudo.

### 2.2 `Note`

```python
@dataclass
class Note:
    start: float    # segundos
    end: float
    midi: float     # altura, MIDI fracionário
```

`duration` é propriedade derivada.

### 2.3 `ScoringConfig`

Toda constante que precisa de calibração vive aqui. Nenhum número mágico no
algoritmo. Valores atuais e justificativa na seção 12.

### 2.4 `ScoreBreakdown`

Resultado de uma avaliação.

| Campo | Tipo | Significado |
|---|---|---|
| `total` | float | 0 a 100, nota final |
| `pitch` | float | 0 a 100, afinação |
| `timing` | float | 0 a 100, ritmo |
| `stability` | float | 0 a 100, firmeza da nota |
| `dynamics` | float | 0 a 100, variação de volume |
| `coverage` | float | 0 a 100, percentual de notas cantadas |
| `octave_offset` | int | oitavas aplicadas ao usuário |
| `time_offset` | float | offset residual detectado, segundos |
| `notes_total` | int | notas da referência |
| `notes_attempted` | int | notas efetivamente cantadas |
| `notes_with_onset` | int | notas que contribuíram para o ritmo |
| `per_note` | list[dict] | detalhe nota a nota |
| `version` | int | `SCORING_VERSION` usada |

`to_dict()` serializa. `summary()` formata para terminal.

---

## 3. `scoring.py` — algoritmo de avaliação

Módulo puro: sem áudio, sem arquivos, sem rede, sem estado global. É o mesmo
código que o servidor usa para calcular a nota oficial.

`SCORING_VERSION = 2` (desde 22/12/2026, regra do ritmo em 3.6 e 3.7).
Incrementar sempre que uma mudança altere notas já calculadas.

### 3.1 Conversões

```
midi = 69 + 12·log₂(f / 440)        para f > 0, senão NaN
f    = 440 · 2^((midi − 69) / 12)
```

### 3.2 `_median_filter_nan(x, k)`

Mediana móvel de janela `k` que ignora NaN. Usada para tirar o jitter do
contorno antes de segmentar. Implementação em laço Python; custo irrelevante
porque roda uma vez por música na ingestão, não em tempo real.

### 3.3 `segment_notes(track, cfg)` — contorno para notas

Converte o contorno contínuo de F0 do vocal isolado numa sequência de notas
discretas.

```
midi ← mediana móvel de median_filter_frames quadros

para cada quadro i:
    se NaN:
        silent_run += 1
        se uma nota está aberta e silent_run ≥ max_gap/hop:
            fecha a nota
    senão:
        silent_run ← 0
        se nenhuma nota aberta: abre
        senão se |midi[i] − mediana(acumulado)| > max_pitch_jump:
            fecha a nota e abre outra em i
        senão: acumula

ao fechar: descarta se (end − start) < min_note_duration
           altura da nota = mediana do acumulado
```

Três condições quebram uma nota: silêncio maior que `max_gap`, salto de altura
maior que `max_pitch_jump`, ou fim do contorno.

**Por que mediana e não média** para a altura da nota: o ataque costuma ter
glissando. A média puxa a nota na direção do ataque; a mediana ignora.

**Por que descartar notas curtas:** quase sempre são artefato do detector, não
nota cantada.

### 3.4 `estimate_octave_offset(notes, user)`

```
diffs ← [ mediana(user no intervalo da nota) − nota.midi  para cada nota ]
offset ← round( mediana(diffs) / 12 )
```

Aplicado como `user.midi − 12·offset`.

Global por performance, não por nota. Por nota permitiria pular de oitava à
vontade sem perder ponto; global corrige o caso real, que é alguém cantar a
música inteira numa tessitura diferente.

### 3.5 `estimate_time_offset(ref, user, cfg)`

```
a ← máscara de vozeamento da referência, com a média removida
b ← máscara de vozeamento do usuário, com a média removida
corr ← correlação cruzada de b contra a
best ← argmax de corr restrito a ±max_lag/hop
devolve best · hop
```

**Sinal:** positivo significa usuário atrasado. A correção é
`user.shifted(−offset)`.

**Por que usar a máscara e não a altura:** a máscara é robusta a quem canta
desafinado. Correlacionar alturas falharia justamente para quem mais precisa de
alinhamento.

**Por que descontar:** quem está 150 ms atrasado na música inteira sofreu
latência de sistema. Erro irregular, que é erro de ritmo de verdade, não some
na correlação global e continua sendo punido.

### 3.6 `_detect_onsets(user, cfg)`

Instantes em que o usuário passa a emitir som após pelo menos `onset_silence` de
silêncio.

```
para cada quadro i vozeado:
    se i == 0 ou nenhum quadro vozeado em [i − onset_silence/hop, i):
        registra ataque em times[i]
```

Trechos em legato não produzem ataque e não contribuem para a dimensão de
ritmo. Desde a versão 2 isso vale também para a **referência**: só entra no
ritmo a nota em que o próprio original ataca, ou seja, que começa até
`onset_match` depois de um silêncio. Antes, uma nota ligada era comparada com o
ataque de uma vizinha. `notes_with_onset` reporta quantas contribuíram.

### 3.7 `score_performance(...)` — o algoritmo principal

**Preparação**

```
time_offset ← estimate_time_offset(ref_track, user_track)
user ← user_track.shifted(−time_offset)
octave ← estimate_octave_offset(ref_notes, user)
user.midi ← user.midi − 12·octave
onsets ← _detect_onsets(user)
ref_onsets ← _detect_onsets(ref_track)
```

**Por nota da referência**

```
idx       ← quadros do usuário dentro de [nota.start, nota.end)
voiced    ← subconjunto de idx com midi não-NaN
frac      ← |voiced| / |idx|

se frac < min_coverage_frac:
    nota marcada como não cantada
    NÃO entra na média de afinação
    continua para a próxima
```

A nota não cantada fica fora da média de afinação de propósito. A punição vem
da cobertura, que é multiplicativa. Somar zero na afinação puniria duas vezes a
mesma falha.

```
core   ← voiced a partir de idx[0] + onset_skip/hop
         (se sobrar menos de 2 quadros, usa voiced inteiro)
sung   ← user.midi[core]

AFINAÇÃO
cents  ← (mediana(sung) − nota.midi) · 100
p      ← exp( −(cents / pitch_sigma_cents)² )
acumula p ponderado pela duração da nota

ESTABILIDADE
spread ← desvio_padrão(sung) · 100
s      ← exp( −(spread / stability_sigma_cents)² )
acumula s ponderado pela duração da nota

RITMO
se o original ataca a até onset_match do início da nota
e existe ataque do usuário a menos de onset_search dele:
    dev ← ataque − nota.start
    t   ← exp( −(dev / timing_sigma_s)² )
    acumula t na lista (média simples, não ponderada)
```

`onset_skip` existe porque subir deslizando até a nota é articulação normal em
canto, não erro.

**Agregação**

```
afinação      ← Σ(p·dur) / Σ(dur)              sobre notas cantadas
estabilidade  ← Σ(s·dur) / Σ(dur)              sobre notas cantadas
ritmo         ← média dos t                    sobre notas com ataque
cobertura     ← cantadas / total
dinâmica      ← _dynamics_score(ref, user)

aditivo ← ( w_pitch·afinação + w_timing·ritmo
          + w_stability·estabilidade + w_dynamics·dinâmica ) / Σw

bruto   ← aditivo · cobertura^coverage_exponent · afinação^pitch_gate_exponent

total   ← 100 · bruto^display_gamma
```

A conta das três últimas linhas é a função `combine(...)`. O número que aparece
durante a música (`session.py`) usa a mesma, com as notas julgadas até ali.

**Por que afinação e cobertura aparecem duas vezes**, na soma e como
multiplicador: foi medido. Numa soma ponderada pura, zerar uma dimensão ainda
deixa o resto do peso disponível. Cantar alturas aleatórias no ritmo certo
tirava 47; cantar três notas perfeitas e calar o resto tirava 83. Com os
multiplicadores, 23 e 39.

### 3.8 `_dynamics_score(ref, user)`

```
shift ← round( (user.t0 − ref.t0) / ref.hop )
       índice da referência correspondente ao quadro i do usuário é i + shift

mask  ← quadros em que ambos estão vozeados
a     ← ref.rms[mask]  / percentil_90(ref.rms[mask])
b     ← user.rms[mask] / percentil_90(user.rms[mask])
r     ← correlação de Pearson(a, b)
devolve max(0, r)
```

**O alinhamento por `t0` é obrigatório.** Comparar índice com índice depois de
`shifted()` compara trechos que não se correspondem. Esse foi um dos bugs
encontrados na validação.

**A normalização pelo percentil 90** torna a medida invariante a ganho. Voz
forte e voz fraca com a mesma intenção dinâmica tiram a mesma nota. Percentil 90
e não máximo porque o máximo é sensível a um único estalo.

### 3.9 `speaker_bleed_ratio(mic_rms, playback_rms, vocal_mask)`

```
inst ← ~vocal_mask                 trechos SEM vocal na referência
se |inst| < 50 quadros: devolve 0
r    ← |correlação de Pearson( mic_rms[inst], playback_rms[inst] )|
```

Avaliar só nos trechos sem vocal é o que faz a medida funcionar. Na música
inteira, quem canta de verdade também canta onde o vocal original canta, e a
correlação dá 1.00 para todo mundo. Medido: versão ingênua dava 1.00 para fraude
e 1.00 para performance honesta; versão corrigida dá 0.99 e 0.00.

Limiar de rejeição: 0.6, aplicado em `db.save_performance`.

---

## 4. `yin.py` — detecção de altura em tempo real

Implementação do YIN (de Cheveigné e Kawahara, 2002) em numpy, com a função de
diferença por FFT, mais refinamento espectral.

Roda no cliente. Não usa torch de propósito: o cliente não deve carregar ML.

### 4.1 Constantes

```python
SR = 44100          WINDOW = 2048       HOP = 441      # 10 ms
F_MIN = 65.0        F_MAX = 1100.0      THRESHOLD = 0.15
RMS_GATE = 0.005
_PAD = 4            _MAX_HARM = 4       _REFINE_LIMIT = 30.0   # cents
```

### 4.2 `_difference(frame, tau_max)`

```
W = frame.size − tau_max

d(τ) = Σ_{j=0}^{W−1} ( x[j] − x[j+τ] )²
     = Σ x[j]²  +  Σ x[j+τ]²  −  2·Σ x[j]·x[j+τ]
       └ term1 ┘   └─ term2 ─┘     └── cross ──┘
```

- `term1 = cs[W]`, com `cs` a soma cumulativa de `x²` com zero à esquerda
- `term2 = cs[τ+W] − cs[τ]`, janela de tamanho **fixo** `W` deslocada de τ
- `cross` por `fftconvolve(x, x[:W][::-1])`, lendo em `[W−1 : W−1+tau_max]`

**Armadilha histórica:** escrever `term2 = cs[tau_max+W] − cs[:tau_max]` produz
janelas de tamanho variável, infla `d(τ)` em τ pequeno e empurra o detector para
τ maior. Sintoma: tudo acima de C4 detectado uma oitava ou um sub-harmônico
abaixo. Esse bug existiu e foi corrigido.

### 4.3 `_cumulative_mean_normalized(d)`

```
d'(0) = 1
d'(τ) = d(τ) · τ / Σ_{k=1}^{τ} d(k)
```

Elimina a preferência trivial do YIN por τ = 0 e reduz erro de oitava em relação
à autocorrelação pura.

### 4.4 Busca do mínimo

```
τ ← primeiro valor em [tau_min, tau_max) com d'(τ) < THRESHOLD,
    descendo enquanto d'(τ+1) < d'(τ)

se nenhum: τ ← argmin de d' na faixa
           se d'(τ) > 0.6: devolve não vozeado
```

**Primeiro, não menor.** O menor costuma cair num múltiplo de τ e produzir erro
de oitava para baixo.

`tau_min = SR / F_MAX = 40`, `tau_max = SR / F_MIN + 1 = 679`.

### 4.5 `_parabolic(d, τ)`

Interpolação parabólica entre `d[τ−1]`, `d[τ]`, `d[τ+1]`:

```
δ = (a − c) / (2·(2b − a − c))        com a,b,c os três valores
τ_refinado = τ + δ
```

Sem isso, a resolução em notas agudas fica grosseira: a 800 Hz, um τ inteiro
vale mais de 20 cents.

### 4.6 `_spectral_refine(frame, f0, sr)` — o refinamento que fez a diferença

A resolução do YIN é limitada pelo passo inteiro de τ. A 988 Hz o período tem
44,6 amostras, então um τ já vale 38 cents, e a parábola não recupera isso.
Medido: 27 cents de erro.

```
espectro ← |rfft( frame · hann(N), n = N·_PAD )|
df ← sr / (N·_PAD)

para k em 1.._MAX_HARM:
    procura o pico perto de f0·k, numa janela de ±2 bins
    interpola quadraticamente o pico no log-magnitude
    candidato ← (pico + δ) · df / k
    guarda o candidato do harmônico de maior magnitude

se |1200·log₂(candidato / f0)| ≤ _REFINE_LIMIT: devolve candidato
senão: devolve f0
```

**A ideia:** a resolução do espectro é fixa em Hz. Medir o 4º harmônico e
dividir por 4 dá precisão quatro vezes melhor em cents.

**A trava é essencial.** Só aceita a correção dentro de ±30 cents. Assim o
refinamento nunca introduz erro de oitava, que é exatamente o que o YIN já
resolveu.

Resultado medido: pior erro caiu de 15,3 para **0,4 cents**. Custo total por
quadro: **0,29 ms**, contra orçamento de 10 ms.

### 4.7 `detect(frame, ...) -> (f0, confiança, rms)`

Devolve `f0 = 0.0` quando não há altura definida. Confiança é `1 − d'(τ)`.
Porta de silêncio por RMS antes de qualquer cálculo.

### 4.8 `StreamingPitch`

Buffer alimentado pelo callback de áudio.

| Método | Papel |
|---|---|
| `push(block)` | Empurra amostras. Converte estéreo para mono por média |
| `poll()` | Consome o que der, devolve `(t, f0, conf, rms)` por quadro |
| `to_arrays(conf_min)` | Devolve `(midi com NaN, rms)` na grade do hop |

**O callback de áudio roda em thread de tempo real e não pode fazer nada caro.**
O padrão correto é o callback copiar o bloco para uma `queue.Queue` e outra
thread chamar `push` e `poll`. É o que `sing.py` faz.

---

## 5. `prepare.py` — extração da referência

CLI. Roda uma vez por música, no servidor, com GPU.

```
python prepare.py <fonte> --out <dir> [--model htdemucs|htdemucs_ft]
                                      [--crepe full|tiny] [--device cuda]
                                      [--keep-work]
```

### 5.1 `run_demucs(src, workdir, model, device)`

Subprocess: `python -m demucs --two-stems=vocals -n <model> -d <device> -o <workdir> <src>`

`--two-stems=vocals` pede só os dois stems que interessam, evitando gastar tempo
separando bateria e baixo.

Saída em `<workdir>/<model>/<stem>/{vocals.wav, no_vocals.wav}`.

### 5.2 `extract_reference(vocals, device, model)`

Usa **torchcrepe**, não crepe. O Demucs já traz torch, então a versão PyTorch
evita arrastar TensorFlow só por isso.

```
áudio ← torchaudio.load, média dos canais, resample para 16000 Hz
pitch, periodicity ← torchcrepe.predict(hop=160, fmin=50, fmax=1100,
                                         batch_size=512, return_periodicity=True)
periodicity ← torchcrepe.filter.median(periodicity, 3)
pitch       ← torchcrepe.filter.mean(pitch, 3)
pitch       ← torchcrepe.threshold.At(0.21)(pitch, periodicity)
midi        ← hz_to_midi(pitch)
rms         ← RMS por bloco de 160 amostras do áudio a 16 kHz
```

**Isolar o vocal antes é o que torna isso viável.** Rodando sobre a mistura, o
detector enxerga baixo e harmonia e devolve um contorno que não corresponde à
melodia que alguém vai cantar.

### 5.3 Saída

```
<out>/
    instrumental.wav     playback
    vocals.wav           guia vocal e fonte da referência
    reference.npz        midi, rms, hop
    notes.json           lista de {start, end, midi}
    meta.json            source, demucs_model, crepe_model, hop_s, notes
```

---

## 6. `sing.py` — runtime de performance

### 6.1 Estrutura

Usa `sounddevice.Stream` **duplex**: entrada e saída no mesmo callback, com
relógio compartilhado. É a materialização da invariante do clock mestre único.

```python
def callback(indata, outdata, frames, time_info, status):
    outdata[:] = mix[pos:pos+frames]      # ou zeros no fim
    pos += frames
    mic_q.put(indata[:, 0].copy())        # só copia e sai
```

A thread principal drena `mic_q`, alimenta `StreamingPitch` e imprime o estado
a cada 100 ms.

### 6.2 Compensação de latência

```
lat_in, lat_out ← stream.latency
comp ← --latency-ms, se informado, senão lat_in + lat_out
```

O contorno do usuário é construído com `t0 = −comp`. O offset residual que
sobrar é detectado e descontado pelo próprio `score_performance`.

### 6.3 Saída

Imprime o `summary()` do breakdown, o índice de vazamento de caixa, as cinco
notas mais desafinadas com os instantes, e grava
`performance_<timestamp>.json` com o detalhe completo.

**Restrição conhecida:** stream duplex exige que entrada e saída compartilhem
taxa de amostragem e que o backend suporte. Em WASAPI compartilhado isso
costuma funcionar com dispositivos diferentes, mas não é garantido.

---

## 7. `db.py` — schema e acesso

SQLite, arquivo único, sem ORM. `PRAGMA journal_mode=WAL`,
`PRAGMA foreign_keys=ON`. `SCHEMA_VERSION = 1`.

### 7.1 `songs`

| Coluna | Tipo | Observação |
|---|---|---|
| `id` | INTEGER PK | |
| `title` | TEXT NOT NULL | padrão "Sem titulo" |
| `artist` | TEXT | |
| `duration_s` | REAL | |
| `license` | TEXT | `user-provided`, `CC-BY-4.0`, etc |
| `provider` | TEXT | nome do `AudioSource` de origem |
| `external_id` | TEXT | id na fonte, ou caminho absoluto se local |
| `source_url` | TEXT | |
| `content_hash` | TEXT **UNIQUE** | SHA-256 do PCM canônico |
| `acoustid` | TEXT | |
| `mbid` | TEXT | MusicBrainz recording id |
| `dir` | TEXT | diretório da música na biblioteca |
| `quality` | TEXT | `fast` ou `full` |
| `playable` | INTEGER | instrumental pronto |
| `has_lyrics` | INTEGER | |
| `has_reference` | INTEGER | pode ser pontuada |
| `has_banner` | INTEGER | |
| `difficulty` | REAL | não calculado ainda |
| `pitch_min`, `pitch_max`, `note_count` | | derivados da referência |
| `created_at`, `updated_at` | REAL | epoch |

Índices: `idx_songs_title`, `idx_songs_ready(playable, has_reference)`.

**As quatro flags são independentes de propósito.** Um campo `stage` sequencial
não representa o preparo real, que não é linear.

### 7.2 `singers`

| Coluna | Observação |
|---|---|
| `name` | como a pessoa digitou |
| `normalized_name` | **UNIQUE**. minúsculas, sem acento, espaços colapsados |
| `color` | para a interface |
| `default_transpose` | tom preferido geral, em semitons |

`normalize_name()` usa `unicodedata.normalize("NFKD", ...)` e remove
combinantes. Sem isso, "João", "joao" e "JOAO " viram três pessoas no ranking.

### 7.3 `singer_prefs`

Chave composta `(singer_id, song_id)`, com `transpose`. `transpose_for()`
consulta esta tabela primeiro e cai para `singers.default_transpose`.

### 7.4 `performances`

Guarda as seis dimensões, `octave_offset`, `time_offset`, `transpose` usado,
`scoring_version`, `bleed`, `heard_speaker`, `rejected`, `reject_reason`, e
**`contour_path`**.

`contour_path` é o que permite recalcular o histórico inteiro quando os pesos
mudarem, em vez de perder as notas antigas. `performances_to_rescore(version)`
devolve as performances de versão antiga que ainda têm contorno salvo.

`heard_speaker=1`: o microfone ouviu a caixa de som. A nota vale e leva um sinal no
ranking. Quem decide é o cliente (`session.final`, pelo volume e pela nota); sem a
decisão dele, `save_performance` usa `bleed > 0.6`.

`rejected=1`: fora do ranking. São as notas zeradas por quem organiza, as recusadas
pela caixa de som até 22/12/2026 e as de um notebook ainda na versão anterior.

### 7.5 `jobs`

| Coluna | Observação |
|---|---|
| `kind` | `fetch`, `normalize`, `separate`, `reference`, `lyrics`, `banner` |
| `priority` | 0 urgente a 3 lote |
| `state` | `pending`, `running`, `done`, `failed`, `cancelled` |
| `depends_on` | FK para outro job. Um pai no máximo |
| `attempts`, `max_attempts` | padrão 3 |
| `progress` | 0 a 1 |
| `payload` | JSON |

Índice `idx_jobs_claim(state, priority, created_at)` serve a consulta de claim.

### 7.6 `sessions` e `session_queue`

`sessions` guarda o token do QR. `session_queue` liga sessão, música, cantor,
posição, estado (`waiting`, `ready`, `singing`, `done`, `skipped`) e
`requested_by`, que é o token de quem pediu, usado para o limite por pessoa.

### 7.7 `ranking(song_id, limit)`

```sql
SELECT s.name, MAX(p.total) AS best, COUNT(*) AS runs
FROM performances p JOIN singers s ON s.id = p.singer_id
WHERE p.rejected = 0 [AND p.song_id = ?]
GROUP BY p.singer_id ORDER BY best DESC
```

Melhor nota, não média. Em festa a pessoa canta uma vez bem e três de
brincadeira, e a média pune quem se divertiu.

### 7.8 `feedback`

Comentários e avisos de erro escritos na página do celular (23/12/2026).

| Coluna | Observação |
|---|---|
| `session_id` | festa em que foi escrito |
| `name` | vazio quando a pessoa não quis se identificar. Não se liga a `singers` |
| `kind` | `comentario` ou `erro` |
| `body` | até 1000 letras |
| `uid` | **UNIQUE**. Número criado no celular: mensagem reenviada não entra duas vezes |
| `created_at` | hora em que foi escrito, mesmo que chegue depois |

O banco não guarda de qual celular a mensagem veio. O PIN da lista é conferido no
app, como em zerar o ranking e remover música, e não no servidor: um computador
que alcança o servidor pelo Tailscale consegue ler pelo `/api/rpc` sem PIN.

---

## 8. `jobs.py` — fila de processamento

**A fila não executa nada.** Decide qual é o próximo trabalho e registra o que
aconteceu. Quem executa é o worker, em outro módulo. A separação é o que torna o
escalonamento testável sem GPU, sem rede e sem Demucs instalado.

### 8.1 Prioridades

```python
class Priority(IntEnum):
    URGENT = 0     # pedida para cantar agora
    SESSION = 1    # fila da sessão
    UPGRADE = 2    # melhoria de qualidade
    BATCH = 3      # reprocessamento em massa
```

### 8.2 Pipeline

```python
PIPELINE = [
    ("fetch",     None),         # só para fonte remota
    ("normalize", "fetch"),
    ("separate",  "normalize"),
    ("reference", "separate"),
    ("lyrics",    "normalize"),  # paralelo à separação
    ("banner",    "normalize"),
]

UNLOCKS = {
    "separate":  "playable",
    "reference": "has_reference",
    "lyrics":    "has_lyrics",
    "banner":    "has_banner",
}
```

Cada etapa tem no máximo um pai, por isso a árvore cabe na coluna `depends_on`.
Múltiplos pais exigiriam mudar o schema.

### 8.3 `claim()`

```sql
SELECT j.* FROM jobs j
LEFT JOIN jobs p ON p.id = j.depends_on
WHERE j.state = 'pending'
  AND j.attempts < j.max_attempts
  AND (j.depends_on IS NULL OR p.state = 'done')
ORDER BY j.priority ASC, j.created_at ASC, j.id ASC
LIMIT 1
```

Marca como `running`, grava `started_at` e incrementa `attempts`.

### 8.4 Máquina de estados

```
            ┌──────────────────────────────────┐
            │                                  │ fail() com tentativa restante
            ▼                                  │
pending ──claim()──► running ──complete()──► done
   ▲                    │
   │                    └──fail() sem tentativa──► failed
   │                                                  │
   │                                                  │ cancela subárvore
   │                                                  ▼
   └──────────requeue_failed()───────────────────► cancelled
```

`complete()` levanta a flag correspondente em `UNLOCKS`.

`fail()` devolve `True` se ainda vai tentar de novo. Esgotadas as tentativas,
chama `_cancel_descendants`, que percorre a subárvore em largura e cancela tudo
que não esteja `done` ou `cancelled`.

**Sem a cascata**, um `fetch` que falhou deixa `normalize` e `separate`
pendentes para sempre, e a fila parece travada sem motivo visível.

### 8.5 `bump(song_id, priority)`

```sql
UPDATE jobs SET priority = ?
WHERE song_id = ? AND state = 'pending' AND priority > ?
```

A cláusula `priority > ?` garante que **nunca rebaixa**. Rebaixar faria uma
música já urgente voltar para trás ao ser enfileirada por outra pessoa.

### 8.6 Outros

| Método | Papel |
|---|---|
| `enqueue_pipeline(song, prio, needs_fetch)` | Cria a cadeia inteira já ligada |
| `enqueue(...)` | Um job avulso |
| `progress(id, v)` | Grava progresso, limitado a [0,1] |
| `requeue_failed(song_id)` | Reseta `failed` e `cancelled`. É o botão atualizar biblioteca |
| `song_progress(song_id)` | Estado de preparo para a tela e a página da festa |
| `stats()` | Contagem por estado |

---

## 9. `providers/` — fontes de música

### 9.1 `base.py`

`API_VERSION = 1`.

```python
@dataclass
class Candidate:
    provider: str
    external_id: str | None
    title: str | None          # pode vir vazio; o fingerprint resolve
    artist: str | None
    duration_s: float | None
    license: str = "unknown"
    audio_format: str | None
    source_url: str | None
    thumbnail_url: str | None
    local_path: Path | None    # preenchido por fontes locais
    may_fetch: bool = True     # só significativo em fonte remota

@dataclass
class Capabilities:
    can_search: bool
    can_resolve_url: bool
    url_patterns: list[str]    # regex, roteia link colado
    config_keys: list[str]     # a UI de configuração se monta sozinha

class AudioSource(Protocol):
    name: str
    api_version: int
    capabilities: Capabilities
    def search(self, query, limit) -> list[Candidate]: ...
    def resolve(self, url) -> Candidate | None: ...
    def fetch(self, candidate, staging) -> Path: ...
```

**O ponto de extensão não é "provider de busca", é "qualquer coisa que produza
um arquivo de áudio mais metadados candidatos".** Isso acomoda arquivo local,
API de hoje e API de amanhã sem caso especial.

Exceções: `ProviderError`, `NotPermitted`.

### 9.2 `registry.py`

| Método | Papel |
|---|---|
| `register(p)` | Recusa quem tiver `api_version` diferente, com log |
| `load_builtin(config)` | Importa de `providers.<nome>` para cada nome em `BUILTIN` |
| `load_contrib(folder, config)` | Varre `*.py`, ignora os que começam com `_` |
| `route_url(url)` | Casa a URL contra os `url_patterns` de quem resolve URL |
| `search_all(q, limit)` | Busca federada. **Exceção em uma fonte não derruba as outras** |

Um módulo pode expor `PROVIDER` (instância pronta) ou `build(config)`.

Varredura de diretório em vez de entry points do setuptools: para projeto
pessoal, acrescentar uma fonte deve ser copiar um arquivo, não reinstalar
pacote.

### 9.3 `local_files.py`

`AUDIO_EXT = {.mp3 .flac .wav .m4a .aac .ogg .opus .wma .aiff}`

| Método | Papel |
|---|---|
| `scan(folder, recursive)` | Lista candidatos |
| `scan_watch_folder()` | Varre a pasta configurada |
| `resolve(url)` | Aceita `file://`, caminho Windows ou POSIX |
| `fetch(c, staging)` | **Copia** para o staging. Nunca trabalha sobre o original |

`_candidate()` tenta separar artista e título do nome do arquivo pelos
separadores ` - `, ` _ `, ` – `, mas isso é **só chute inicial**. Quem decide é
o fingerprint mais MusicBrainz.

Arquivo local entra com `license="user-provided"` e `may_fetch=True`.

### 9.4 `youtube.py`

Cliente HTTP da API local em Go (api-golang-music-download-youtube). Config:
`{"api_url": "http://localhost:8090"}`, vinda de `youtube_api` nas
configurações do app; vazio desliga busca e resolução.

| Método | Papel |
|---|---|
| `search(q, limit)` | `GET /search?q=&max_results=min(limit, 15)` |
| `resolve(url)` | Casa `youtube.com/watch?v=`, `youtu.be/`, `shorts/`; busca pelo id |
| `fetch(c, staging)` | `GET /convert?youtubelink=&format=mp3` (até 600 s), depois baixa `/download/<arquivo>` para `youtube-<id>.mp3` |

- Artista e título saem do título do vídeo (`Artista - Música (Lyrics)`); sem
  ` - `, o canal vira artista (sem o sufixo ` - Topic`).
- `license = LICENSE_UNKNOWN` e `may_fetch=True` sempre: a API não informa
  licença e o usuário escolheu liberar tudo (PROJETO.md 5.4).
- `NetError` e `{"error": true}` da API viram `ProviderError`, que o
  `Downloader` mostra como aviso `YouTube: ...` sem afetar as outras fontes.

---

## 10. `ingest/` — normalização e identificação

### 10.1 `normalize.py`

Saída canônica: **WAV 44100 Hz, 2 canais, pcm_s16le**. É a taxa que o resto do
projeto assume, do Demucs ao detector no cliente.

```
probe(src)      → ffprobe -print_format json -show_format -show_streams
normalize(src, dest_dir) → Normalized
```

`Normalized` carrega `path`, `original`, `duration_s`, `content_hash`, `tags`,
`source_codec`, `source_bitrate`, `lossy`.

Validações que levantam `NormalizeError`: arquivo inexistente, sem faixa de
áudio, duração menor ou igual a 1 segundo, ffmpeg falhando.

`quality_warning()` devolve aviso quando a fonte é lossy abaixo de 160 kbps.
Existe porque o Demucs em fonte comprimida deixa resíduo de voz audível no
instrumental, e é melhor avisar na importação do que depois de a pessoa cantar.

`hash_pcm(wav)`: SHA-256 do arquivo **pulando os 44 bytes do cabeçalho RIFF**,
que carrega metadado variável. Pega reimportação exata; **não** pega a mesma
música em formatos diferentes, porque o PCM de um MP3 e de um FLAC não é igual.
Esse caso é do fingerprint acústico.

`LOSSY = {mp3, aac, opus, vorbis, wmav2, wmav1, ac3}`

### 10.2 `fingerprint.py`

| Função | Papel |
|---|---|
| `available()` | `fpcalc` está no PATH? |
| `compute(path)` | Roda `fpcalc -json`. **Devolve `None` se ausente** |
| `identify(fp, api_key)` | POST para `api.acoustid.org/v2/lookup`, `meta=recordings` |
| `best_metadata(ident, tags, guess, min_score=0.7)` | Decide a procedência |

Ordem de precedência em `best_metadata`: fingerprint confiável, depois tags do
arquivo, depois chute do nome.

**O limiar de 0.7 existe** porque um match fraco do AcoustID é pior que a tag
que a pessoa já tinha. Trocar metadado correto por palpite irrita mais do que
ajuda.

Toda a identificação é **opcional**. Sem `fpcalc` ou sem rede, a ingestão segue
com tags e nome do arquivo. Identificação melhora o catálogo, não é requisito
para cantar.

---

## 11. Formatos de arquivo

### `reference.npz`

```
midi : float64[n]   altura em MIDI fracionário, NaN onde não vozeado
rms  : float64[n]   envelope de energia
hop  : float64      sempre 0.01
```

### `notes.json`

```json
[ {"start": 1.2345, "end": 1.8901, "midi": 67.012}, ... ]
```

Arredondado para 4 casas em tempo e 3 em altura.

### `meta.json`

```json
{ "source": "...", "demucs_model": "htdemucs", "crepe_model": "full",
  "hop_s": 0.01, "notes": 42 }
```

### `performance_<timestamp>.json`

`ScoreBreakdown.to_dict()`, incluindo `per_note`.

---

## 12. Constantes e justificativas

### `ScoringConfig`

| Constante | Valor | Justificativa |
|---|---|---|
| `pitch_sigma_cents` | 60.0 | Desvio onde a nota cai para 0,37. Botão principal de severidade |
| `timing_sigma_s` | 0.13 | Timing de canto é frouxo. 130 ms de tolerância |
| `stability_sigma_cents` | 70.0 | Vibrato de ±50 cents dá desvio ~35, nota 0,78 |
| `w_pitch` | 0.55 | Afinação é o que define canto |
| `w_timing` | 0.22 | |
| `w_stability` | 0.15 | |
| `w_dynamics` | 0.08 | Menor peso: é a dimensão mais frágil |
| `coverage_exponent` | 0.8 | Multiplicador. 75% de cobertura custa 20% |
| `pitch_gate_exponent` | 0.25 | Multiplicador. Impede nota alta com afinação ruim |
| `min_note_duration` | 0.08 | Abaixo disso é artefato do detector |
| `max_pitch_jump` | 0.9 | Quase um semitom. Separa notas vizinhas |
| `max_gap` | 0.06 | 60 ms de silêncio quebram a nota |
| `median_filter_frames` | 5 | 50 ms de suavização |
| `onset_skip` | 0.06 | Ignora o ataque. Glissando é articulação, não erro |
| `min_coverage_frac` | 0.35 | Abaixo disso a nota conta como não cantada |
| `onset_silence` | 0.06 | Silêncio mínimo antes de um ataque |
| `onset_search` | 0.40 | Janela de busca de ataque em torno da nota |
| `onset_match` | 0.05 | Distância até o ataque do original para a nota contar no ritmo |
| `max_lag` | 0.30 | Busca de offset residual, ±300 ms |
| `display_gamma` | 1.0 | Curva de exibição. **Não calibrado** |

### `yin.py`

| Constante | Valor | Justificativa |
|---|---|---|
| `WINDOW` | 2048 | Cobre ~2 períodos de 65 Hz com `W = 1369` |
| `HOP` | 441 | 10 ms a 44100 Hz. Casa com a grade do CREPE |
| `F_MIN` | 65.0 | C2. Abaixo da voz masculina grave |
| `F_MAX` | 1100.0 | ~C#6. Acima do soprano em karaokê |
| `THRESHOLD` | 0.15 | Limiar absoluto do YIN. Valor clássico do artigo |
| `RMS_GATE` | 0.005 | Porta de silêncio |
| `_PAD` | 4 | Zero-padding do espectro. Bin vai a 5,4 Hz |
| `_MAX_HARM` | 4 | Harmônico mais alto usado no refinamento |
| `_REFINE_LIMIT` | 30.0 | Trava. Refinamento nunca pode causar erro de oitava |

### Outras

| Constante | Valor | Onde |
|---|---|---|
| `SR`, `CHANNELS` | 44100, 2 | `normalize.py`, formato canônico |
| `CREPE_SR`, `CREPE_HOP` | 16000, 160 | `prepare.py` |
| limiar de vazamento (põe o sinal na nota) | 0.6 | `session.BLEED_LIMIT`, `db.save_performance` |
| limiar de bitrate | 160000 | `normalize.quality_warning` |
| `min_score` do AcoustID | 0.7 | `fingerprint.best_metadata` |
| `max_attempts` | 3 | schema de `jobs` |

---

## 13. Protocolo cliente/servidor (planejado, não implementado)

Registrado para orientar a implementação.

### Endpoints previstos

| Método | Rota | Papel |
|---|---|---|
| GET | `/catalog?since=<ts>` | Catálogo, com delta |
| GET | `/song/{id}/package` | Pacote completo para pré-carregar |
| GET | `/song/{id}/progress` | Estado de preparo |
| POST | `/upload` | Upload em lote, com retomada |
| POST | `/library/refresh` | Botão atualizar biblioteca |
| POST | `/library/upgrade` | Botão melhorar qualidade |
| GET | `/search?q=` | Busca federada nos providers |
| POST | `/acquire` | Enfileira download de um `Candidate` |
| POST | `/performance` | Envia contorno, recebe nota oficial |
| GET | `/ranking?song_id=` | Ranking |
| GET/POST | `/queue` | Fila de sessão |
| GET/POST | `/singers` | Perfis |

### Pacote da música

Instrumental em Opus 96 a 128 kbps (~4 MB para 4 minutos), letras com timing,
`notes.json`, `reference.npz`, banner. Versionado por hash para invalidar o
cache do cliente.

### Regras de transporte

- **Pré-carregamento obrigatório.** O play só libera com o pacote inteiro em
  disco
- **Prefetch da próxima da fila** durante a execução da atual
- **Cache persistente** indexado por id mais hash de versão
- **Envio da pontuação com fila local e retry.** Queda do túnel no meio da
  música não interrompe nada, porque tudo já está em disco
- **Autenticação:** token estático no config. Dentro do tailnet a própria rede
  é a fronteira de confiança

### Página da festa

Servida pelo **cliente**, não pelo servidor. QR aponta para
`http://<ip-local-do-notebook>:8080/?s=<token>`. Token rotacionado por sessão.
Limite de 3 músicas pendentes por pessoa. O anfitrião reordena e remove pela
tela do notebook.
