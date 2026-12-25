# AGENTE.md

**Manual de operação para um modelo de linguagem que vá continuar este
projeto.** Não descreve o que o software faz; isso está em `PROJETO.md`. Aqui
estão as regras de como trabalhar nele sem quebrar o que já funciona.

---

## 0. Ordem de leitura

1. **Este arquivo**, inteiro, antes de escrever qualquer linha
2. `PROJETO.md` para o contexto e as decisões
3. `TECNICO.md` quando precisar do detalhe de um módulo específico
4. O código do módulo que você vai mexer

Não comece a codar depois de ler só o item 1.

---

## 1. Invariantes

Coisas que não podem ser mudadas sem decisão explícita do usuário. Se uma
tarefa parecer exigir quebrar uma destas, pare e pergunte.

### 1.1 Áudio de microfone nunca cruza a rede

Toda a arquitetura cliente/servidor existe por causa disto. Qualquer proposta de
desktop remoto com encaminhamento de microfone, streaming de áudio de entrada,
ou análise de pitch no servidor a partir de áudio enviado pelo cliente está
errada. O motivo está em `PROJETO.md` seção 3.

### 1.2 A música inteira é pré-carregada antes do play

Nada de streaming progressivo durante a performance. Jitter de rede no clock de
playback destrói o alinhamento temporal, que é a base do scoring de ritmo.

### 1.3 Um clock mestre único

Letras, barras de altura e janelas de pontuação leem todos da posição de
playback do dispositivo de áudio. Nunca de `time.time()`, que deriva em dois
minutos.

### 1.4 Grade de 10 ms em todo lugar

Referência e usuário usam hop de 10 ms. No cliente isso é 441 amostras a
44100 Hz; no CREPE é 160 amostras a 16000 Hz. Casar as grades evita reamostrar
contorno na hora de pontuar. Se mudar, muda nos dois lados ao mesmo tempo.

### 1.5 Altura em MIDI fracionário, nunca em Hz

Média, desvio e distância só fazem sentido em escala logarítmica. `69.0` é A4.
Converter com `hz_to_midi` e `midi_to_hz` de `scoring.py`.

### 1.6 NaN para não vozeado, nunca zero

Zero é uma altura MIDI válida. Usar zero como sentinela introduz notas
fantasma na região grave.

### 1.7 Tempo sempre em segundos

Nunca em quadros, amostras ou milissegundos nas interfaces entre módulos.
Milissegundos só na apresentação ao usuário.

### 1.8 Arquivo original nunca é modificado

O pipeline trabalha sobre cópia no staging. O original pode ser a única cópia
que a pessoa tem.

### 1.9 `scoring.py` permanece puro

Sem áudio, sem arquivos, sem rede, sem estado global. É o mesmo código que roda
no servidor para a nota oficial. Se precisar de I/O, põe em outro módulo.

### 1.10 Filtros de áudio do sistema ficam desligados na captura

Cancelamento de eco, supressão de ruído e ganho automático destroem a avaliação.
O AGC mata a dimensão de dinâmica e a supressão de ruído deforma o contorno de
altura. Em navegador, isso significa passar `echoCancellation: false`,
`noiseSuppression: false`, `autoGainControl: false` ao `getUserMedia`. Em
WASAPI, não ativar processamento de voz.

---

## 2. Convenções de código

| Aspecto | Convenção |
|---|---|
| Identificadores | Inglês (`score_performance`, `pitch_track`) |
| Comentários e docstrings | Português |
| Acentuação no código | **Nenhuma**, nem em comentário. Evita problema de encoding em terminal do Windows |
| Comentários | Explicam **por quê**, não o quê. Preferencialmente citando a medição que motivou a escolha |
| Configuração | Em dataclass (`ScoringConfig`), nunca hardcoded no algoritmo |
| Constantes mágicas | Nomeadas no topo do módulo, com comentário justificando o valor |
| Erros | Exceção específica por módulo (`NormalizeError`, `ProviderError`) |
| Degradação | Componente opcional ausente devolve `None` e loga, nunca derruba o fluxo |

### Sobre comentários

O padrão deste projeto é comentar decisões, não mecânica. Exemplo do que se
espera:

```python
# Correlacionar microfone com playback na musica inteira nao funciona: quem
# canta de verdade tambem canta nos trechos onde o vocal original canta, e a
# correlacao sai alta para todo mundo. Isso foi medido, a versao ingenua dava
# 1.00 tanto para fraude quanto para performance honesta.
```

E o que não se espera:

```python
# Calcula a correlacao
```

---

## 3. Mapa dos arquivos

```
karaoke-slice/            # validado, roda sem servidor
  scoring.py              # algoritmo de avaliacao, puro
  yin.py                  # deteccao de altura em tempo real
  prepare.py              # demucs + crepe, precisa de GPU
  sing.py                 # toca, captura, pontua, precisa de microfone
  test_slice.py           # 13 verificacoes sobre 15 performances sinteticas

karaoke-server/           # espinha dorsal, sem FastAPI ainda
  db.py                   # schema e acesso SQLite
  jobs.py                 # fila com prioridades e dependencias
  providers/
    base.py               # contrato AudioSource
    registry.py           # descoberta, roteamento de URL
    local_files.py        # pasta vigiada, upload, varredura
    _contrib/             # providers de terceiros, carregados em runtime
  ingest/
    normalize.py          # ffmpeg para formato canonico, hash
    fingerprint.py        # chromaprint + acoustid, opcionais
  test_server.py          # 69 verificacoes
```

`scoring.py` e `yin.py` serão compartilhados entre cliente e servidor. Quando
unificar os pacotes, mantenha-os num módulo comum e importado pelos dois, nunca
duplicados.

---

## 4. Como validar uma mudança

**Sempre, antes e depois:**

```bash
cd karaoke-slice  && python test_slice.py
cd karaoke-server && python test_server.py    # exige ffmpeg no PATH
cd karaoke-client && python test_client.py    # partes em paralelo, cerca de 30 s
```

Os três saem com código 1 se algo falhar. `test_client.py fila pin` roda só as
partes pedidas; os nomes estão no fim do arquivo.

`test_slice.py` também imprime a tabela das performances sintéticas. Compare com
a que está em `PROJETO.md` seção 7: qualquer número que se mova sem que você
tenha mexido no algoritmo correspondente é regressão, mesmo com tudo passando.

**Ao tocar no scoring:** a mudança precisa manter a ordem relativa dos 15 casos
sintéticos. Cantar melhor tem que pontuar mais, sempre. Se um caso inverter,
a mudança está errada mesmo que o número pareça razoável.

**Ao tocar no detector:** rode o bloco de precisão do `test_slice.py`. O pior
erro deve ficar abaixo de 5 cents, e o custo por quadro abaixo de 2 ms.

**Ao adicionar comportamento novo:** escreva a verificação junto. O padrão dos
testes é a função `check(label, cond, detail)`, com rótulos que descrevem o
comportamento esperado em português, não o nome da função testada.

---

## 5. Armadilhas já encontradas

Estes três bugs já foram cometidos e corrigidos neste projeto. Se você
reescrever as partes correspondentes, vai cair neles de novo.

### 5.1 Função de diferença do YIN

```python
# ERRADO: janela de tamanho variavel
term2 = cs[tau_max + w] - cs[:tau_max]
# CERTO: janela de tamanho fixo w, deslocada de tau
taus = np.arange(tau_max)
term2 = cs[taus + w] - cs[taus]
```

O erro inflava `d(tau)` em tau pequeno e empurrava o detector para tau maior.
Sintoma: tudo acima de C4 detectado uma oitava ou um sub-harmônico abaixo.

### 5.2 Sinal do offset de tempo

`estimate_time_offset` devolve **positivo quando o usuário está atrasado**. A
correção é `user_track.shifted(-time_offset)`. Inverter o sinal faz a correção
de latência piorar o alinhamento.

### 5.3 Alinhamento por índice em vez de instante

Depois de `shifted()`, duas `PitchTrack` têm `t0` diferente. Comparar
`ref.rms[i]` com `user.rms[i]` compara trechos que não se correspondem. Use
`times()`, ou calcule o deslocamento de índice a partir da diferença de `t0`.
`_note_segment` e `_note_indices` já tratam isso; `_dynamics_score` precisou ser
corrigido.

### 5.4 Teste que conclui jobs cedo demais

Em `test_server.py`, um laço que reclama e conclui jobs em sequência libera
`reference` antes de verificar que só `separate`, `lyrics` e `banner` estavam
disponíveis. Para testar disponibilidade simultânea, reclame sem concluir.

---

## 6. Como fazer tarefas recorrentes

### 6.1 Adicionar um provider de música

1. Criar `providers/<nome>.py`
2. Implementar a classe com `name`, `api_version = API_VERSION`,
   `capabilities`, e os métodos `search`, `resolve`, `fetch`
3. Expor `PROVIDER = MinhaClasse()` ou `build(config) -> MinhaClasse`
4. Adicionar o nome à lista `BUILTIN` em `registry.py`, ou soltar o arquivo em
   `providers/_contrib/` para carga dinâmica
5. Preencher `may_fetch` corretamente. A guarda fica em `jobs.py` antes de
   enfileirar, não na interface
6. `url_patterns` é regex e serve para rotear link colado na caixa única

Provider que não busca declara `can_search=False` e a interface não oferece
busca para ele.

### 6.2 Recalibrar o scoring

1. Mexer apenas em `ScoringConfig`, nunca nas fórmulas
2. Incrementar `SCORING_VERSION` em `scoring.py`
3. Rodar `db.performances_to_rescore(version)` e recalcular o histórico a partir
   dos contornos salvos em `contour_path`
4. Rodar `test_slice.py` e conferir que a ordem relativa dos casos se manteve

**Nunca mude os pesos sem incrementar a versão.** Misturar notas calculadas com
regras diferentes no mesmo ranking é silenciosamente errado.

### 6.3 Mudar o schema do banco

1. Incrementar `SCHEMA_VERSION` em `db.py`
2. Escrever a migração. Hoje não existe mecanismo de migração; `SCHEMA` usa
   `CREATE TABLE IF NOT EXISTS`, que **não altera tabela existente**
3. Se adicionar coluna, precisa de `ALTER TABLE` condicionado à versão lida de
   `meta`

Esta é uma dívida conhecida: o primeiro `ALTER` vai exigir construir o
mecanismo.

### 6.4 Adicionar uma etapa ao pipeline

1. Acrescentar a tupla `(kind, parent)` em `PIPELINE` no `jobs.py`
2. Se a etapa libera alguma capacidade, mapear em `UNLOCKS`
3. Se for opcional (falha não impede cantar), lembrar que hoje a cascata de
   cancelamento é indiscriminada: um filho de etapa opcional que falhe cancela
   seus próprios filhos. Avaliar se precisa de tratamento especial

Cada etapa tem no máximo um pai, porque a árvore cabe na coluna `depends_on`.
Se precisar de múltiplos pais, o schema muda.

---

## 7. O que nunca fazer

- **Escrever um provider de YouTube.** O motivo está em `PROJETO.md` 5.4. Se o
  usuário pedir, explique as duas camadas (termos de uso e qualidade de fonte) e
  deixe a decisão com ele
- **Expor o servidor via Tailscale Funnel como padrão.** É exposição pública de
  um serviço doméstico. Só com pedido explícito e com os limites explicados
- **Rodar dois jobs de GPU em paralelo.** 12 GB comportam Demucs e Whisper
  carregados juntos, mas execução concorrente degrada os dois. Fila serial
- **Colocar `htdemucs_ft` ou WhisperX no caminho crítico.** São 4x e muito mais
  lentos. Via de qualidade só em ociosidade
- **Analisar áudio dentro do callback de tempo real.** O callback copia e sai.
  Análise em outra thread
- **Usar `media` em vez de `mediana`** para agregar altura dentro de uma nota. A
  mediana é robusta ao glissando de ataque; a média não
- **Confiar em `stage` sequencial** para representar disponibilidade. São flags
  independentes

---

## 8. Perguntas que exigem o usuário

Não decida sozinho:

- Qualquer coisa que envolva baixar de fonte cujos termos proíbem
- Mudança nos pesos do scoring depois que houver histórico de performances
- Exposição de qualquer serviço à internet pública
- Apagar ou reprocessar a biblioteca em massa (representa horas de GPU)
- Escolha entre `htdemucs` e `htdemucs_ft` como padrão, porque é troca de
  qualidade por tempo e depende do gosto dele

---

## 9. Estado de validação, resumido

| Componente | Validação |
|---|---|
| `scoring.py` | 15 performances sintéticas, comportamento correto em todas |
| `yin.py` | 0,4 cents de erro, 0,29 ms por quadro |
| Contrato `prepare.py` ↔ `sing.py` | Validado com áudio sintético |
| `db.py`, `jobs.py`, providers, ingest | 69 verificações |
| `prepare.py` executando de fato | **Nunca rodado.** Precisa de GPU |
| `sing.py` executando de fato | **Nunca rodado.** Precisa de microfone |
| Scoring contra voz humana real | **Nunca feito.** É a pendência principal |

Trate `prepare.py` e `sing.py` como código revisado mas não executado. Os
imports de `torch`, `torchaudio`, `torchcrepe`, `sounddevice` e `soundfile`
nunca foram exercitados neste projeto.
