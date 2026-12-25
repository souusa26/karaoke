# FRONTEND.md

**Plano de front-end do cliente.** Destinado a um modelo que vá implementar.

Leia `AGENTE.md` antes deste arquivo: as invariantes do projeto valem aqui
também, em especial a de que o callback de áudio não pode fazer nada caro e a
de que existe um único clock mestre.

> **Ajustes em relação ao plano original (10/12/2026)**
> - Python **3.13**, não 3.11/3.12: é a versão instalada e o PySide6 a suporta.
> - `shared/` fica em `E:\karaoke\shared`, na raiz, e não dentro de
>   `karaoke-client`. Assim servidor, fatia e cliente importam do mesmo lugar
>   sem um depender da pasta do outro.
> - O cliente tem ambiente próprio, `E:\karaoke\.venv-client`, sem torch.
> - O campo `rejected` da seção 7.3 ainda não existe em `scoring.py`. O
>   vazamento de caixa é calculado por `speaker_bleed_ratio`, mas não vai para
>   o resultado. Precisa entrar antes da Fase 4. *(Resolvido no cliente:
>   `session.py` calcula `bleed` e, desde 22/12/2026, `heard_speaker` no lugar
>   de `rejected`; o banco os grava.)*
> - **Fases 6 a 8 em modo local (10/12/2026):** o servidor ainda não tem
>   FastAPI. O cliente usa o mesmo `karaoke-server/db.py` num banco local e
>   serve a página dos convidados ele mesmo. Ver `karaoke-client/README.md`.
> - **Ajustes para a festa (22/12/2026):** no menu, a tela de execução se chama
>   "Cantar" e a de fim de música, "Resultado". A manutenção da biblioteca fica
>   em Configurações > Músicas.
> - **Ajustes do teste como participante (23/12/2026):** a chamada para cantar
>   mostra a foto e o nome grandes, e a música começa depois de uma contagem de
>   3 s. Ver o fim de `karaoke-client/README.md`.

---

## 1. O que está sendo construído

O **cliente nativo**, que roda no notebook. Toca o instrumental, captura o
microfone, detecta altura em tempo real e desenha tudo. Não processa música:
Demucs e CREPE ficam no servidor.

O cliente também serve a página web dos convidados, que é a única parte em
HTML. Todo o resto é QML.

---

## 2. Stack

| Camada | Escolha | Motivo |
|---|---|---|
| Linguagem | Python 3.13 | Mesma do servidor. Reaproveita `scoring.py` e `yin.py` sem reescrever nada |
| UI | **PySide6 com QML** | Aceleração por GPU, animação a 60fps, declarativo. Widgets não dão conta da tela de execução |
| Áudio | `sounddevice` (PortAudio/WASAPI) | Já validado na fatia vertical |
| Empacotamento | PyInstaller | Bundle de 150 a 250 MB, sem ML |
| Página dos convidados | HTML/CSS/JS puro, servido por `aiohttp` | Sem framework. A página tem três telas e vive em celular alheio |

**Não use Qt Widgets.** Não use Electron. Não acrescente framework JS na página
dos convidados.

---

## 3. Dois contextos de leitura

Esta é a restrição de design que mais importa e é fácil de esquecer.

| Contexto | Telas | Distância | Consequência |
|---|---|---|---|
| **TV** | Execução, Fim de música, Fila com QR | 2 a 4 metros | Tipografia grande, baixa densidade, alto contraste, nada de texto pequeno |
| **Perto** | Biblioteca, Configurações, Teste de mic, Ranking | 50 cm | Densidade normal de app desktop |

Trate as telas de TV como se fossem para televisão, porque na prática são. Nada
abaixo de 24px nelas. O ambiente é escuro e quem lê está longe e provavelmente
já bebeu.

---

## 4. Design system

### 4.1 Direção

Karaokê de bar. Fundo quase preto com profundidade, neon saturado, brilho nos
elementos ativos, tipografia pesada. O brilho é funcional e não decorativo:
marca o que está acontecendo agora.

### 4.2 Cores

```
FUNDO
  bg-deep        #0A0612    fundo base, preto arroxeado
  bg-surface     #140C24    cartões, painéis
  bg-elevated    #1E1335    elementos sobrepostos
  bg-overlay     #0A0612CC  véu sobre conteúdo

NEON
  neon-magenta   #FF2D95    primário, identidade
  neon-cyan      #00E5FF    acerto, afinação boa
  neon-violet    #7B2FFF    secundário
  neon-amber     #FFB800    atenção, quase lá
  neon-red       #FF3B30    erro, desafinado

TEXTO
  text-primary   #FFFFFF
  text-secondary #B9A8D0
  text-muted     #9C8CBA    6,6:1 no fundo (até 22/12/2026 era #6B5B86, 3,3:1)
  text-on-neon   #0A0612

ESTADO
  state-ready    #00E5FF    música pronta
  state-working  #FFB800    processando
  state-error    #FF3B30    falhou
  state-idle     #9C8CBA    na fila
```

### 4.3 Cor com significado, vinda do algoritmo

A afinação já é medida em cents em `scoring.py`. Mapeie direto:

```
|desvio| ≤ 25 cents    neon-cyan      afinado
25 a 60 cents          neon-amber     quase
> 60 cents             neon-red       desafinado
```

Esses limiares vêm de `ScoringConfig.pitch_sigma_cents = 60`. Se aquele valor
mudar, estes acompanham.

**Nunca dependa só da cor.** A posição vertical da barra já codifica a altura;
a cor reforça. Daltônico tem que conseguir jogar.

### 4.4 Tipografia

```
Família display    Archivo Black, ou Inter com peso 900
Família texto      Inter
Família números    Inter com tabular-nums  (pontuação não pode "pular")

TV
  hero         72px / 900 / -0.02em      pontuação final
  title        48px / 800
  lyric-active 56px / 800                letra sendo cantada
  lyric-next   40px / 600                próxima linha
  label        24px / 600

Perto
  h1           32px / 800
  h2           24px / 700
  body         16px / 400
  caption      13px / 500
  mono         14px        valores técnicos: Hz, cents, ms
```

Sempre `tabular-nums` em qualquer número que atualize em tempo real. Sem isso a
pontuação treme enquanto sobe.

### 4.5 Espaçamento, raio, brilho

```
espaçamento   4, 8, 12, 16, 24, 32, 48, 64, 96
raio          sm 8   md 14   lg 22   pill 999
brilho        glow-sm   0 0 12px <cor>66
              glow-md   0 0 24px <cor>88
              glow-lg   0 0 48px <cor>AA
```

Brilho só em elemento ativo. Tudo brilhando é igual a nada brilhando.

### 4.6 Movimento

```
instant   90ms    toque de botão
quick     160ms   troca de estado
smooth    280ms   transição de tela
dramatic  600ms   revelação da pontuação
```

Curva padrão `OutCubic`. A revelação da pontuação usa `OutBack` com leve
ultrapassagem.

**Nada anima na tela de execução exceto o que representa áudio.** Decoração em
movimento durante a música rouba quadro de onde importa.

---

## 5. Arquitetura

### 5.1 Estrutura

```
shared/                    na raiz E:\karaoke, importado por todos
  scoring.py
  yin.py
karaoke-client/
  main.py                  QApplication, registra bridges, carrega QML
  bridges/
    audio_bridge.py        estado de áudio em tempo real  -> QML
    library_bridge.py      catálogo e progresso de preparo
    session_bridge.py      fila de cantores, QR, perfis
    settings_bridge.py     configurações persistidas por dispositivo
  engine/
    player.py              playback e CLOCK MESTRE
    capture.py             captura de microfone, thread própria
    realtime.py            orquestra captura -> yin -> comparação
    calibration.py         medida e refino de latência
    guest_server.py        aiohttp, serve a página dos convidados
  qml/
    Main.qml
    theme/
      Theme.qml            singleton com todos os tokens da seção 4
      Typography.qml
    components/
      NeonButton.qml
      PitchLane.qml        a pista de barras de afinação
      LyricBlock.qml
      ScoreCounter.qml
      SongCard.qml
      LevelMeter.qml
      StateBadge.qml
      QueueItem.qml
    screens/
      MicTestScreen.qml
      PerformScreen.qml
      ResultScreen.qml
      LibraryScreen.qml
      QueueScreen.qml
      SettingsScreen.qml
      RankingScreen.qml
  web/                     página dos convidados
    index.html
    app.js
    style.css
```

`shared/` existe para que `scoring.py` e `yin.py` **não sejam duplicados** entre
cliente e servidor. Nunca copie esses dois arquivos.

### 5.2 Fluxo de dados em tempo real

```
callback de áudio (thread de tempo real)
    escreve bloco do instrumental na saída
    copia bloco do microfone para uma queue.Queue
    NADA MAIS. Sem análise, sem alocação, sem sinal Qt.
        │
        ▼
thread de análise (100 Hz, a cada 10 ms)
    drena a queue
    StreamingPitch.push + poll  ->  (t, f0, conf, rms)
    compara com a referência naquele instante
    acumula no histórico
        │
        ▼ throttle para 60 Hz
AudioBridge (QObject)
    propriedades: currentTime, userMidi, refMidi, centsOff, level, score
    emite um único sinal por quadro de vídeo, não por quadro de áudio
        │
        ▼
QML
    bindings reagem, cena gráfica desenha
```

**A diferença entre 100 Hz de análise e 60 Hz de tela é intencional.** Emitir
sinal Qt a 100 Hz desperdiça. Agregue e emita no ritmo da tela.

### 5.3 O truque que torna a pista de afinação barata

As notas da referência **são conhecidas antes da música começar**. Não as
desenhe a cada quadro.

```
Item  (a pista, com clip)
  └── Item  (a faixa, largura = duração total × pixels por segundo)
        ├── Rectangle  nota 1   x = start × pps,  y = f(midi),  w = dur × pps
        ├── Rectangle  nota 2
        └── ...                 criadas UMA VEZ, via Repeater sobre o modelo
  └── Shape/ShapePath  trilha cantada pelo usuário, só acrescenta pontos
  └── Item  indicador do usuário, só muda o y
```

Anime apenas `faixa.x = -(currentTime × pps)`. Isso é uma única translação por
quadro, que a cena gráfica resolve sem esforço. O indicador do usuário muda só
de `y`.

**Não use QML Canvas para a pista inteira.** Repintar tudo a cada quadro é o
caminho mais fácil para engasgar a 60fps.

### 5.4 Letras

Um `Repeater` de `Text` por palavra, dentro de um `Flow`. Cada palavra liga a
cor a `currentTime >= word.start`. A linha ativa e a próxima ficam visíveis;
as demais, fora da tela.

Não use um `Text` único com máscara em gradiente: quebra com fonte proporcional
e dificulta o destaque por palavra.

A linha seguinte entra até 0,6 s antes da voz, para dar tempo de ler, mas espera a
atual ser cantada inteira (desde 23/12/2026). Trocar sempre 0,6 s antes tirava da tela
palavras que ainda iam ser cantadas.

### 5.5 Persistência local

`QSettings` para preferências de UI. Um `settings.json` ao lado do executável
para o que o motor de áudio lê. **Configurações de áudio são indexadas por
identificador de dispositivo**, nunca globais: trocar de fone não pode zerar a
calibração de latência.

---

## 6. Ordem de implementação

A ordem foi escolhida para que o maior risco técnico seja atacado primeiro, com
o menor escopo possível, e sem depender do servidor.

### Fase 1 — Fundação

Tema, tipografia, componentes base, shell de navegação, uma tela vazia por
destino.

Pronto quando: o app abre, navega entre telas vazias, e `Theme.qml` contém
todos os tokens da seção 4.

### Fase 2 — Tela de teste de microfone ← **comece o trabalho de verdade aqui**

Parece tela secundária. Não é. É o menor escopo que exercita o subsistema mais
difícil: captura em tempo real, detecção de altura, e desenho a 60fps. Sem
servidor, sem letra, sem pontuação, sem fila.

Conteúdo:
- Seletor de dispositivo de entrada e saída
- Medidor de nível com marcação de clipping
- Nota detectada ao vivo: `A3 · 220.4 Hz · +3 cents`
- Mini pista mostrando os últimos 3 segundos cantados
- Botão de aferição de ruído de fundo: pede 3 segundos de silêncio, mede o piso
  e sugere o limiar do gate
- Botão de calibração de latência, com slider de ajuste fino
- Teste de nota sustentada, mostrando a estabilidade

Pronto quando: você canta e vê a nota certa, sem engasgo, com latência
compensada. **Se esta tela não ficar fluida, nenhuma outra vai ficar.**

### Fase 3 — Tela de execução

Reaproveita o motor da Fase 2 e acrescenta instrumental, referência e letra.

Pronto quando: a música inteira toca sincronizada com a letra e a pista, e ao
final `score_performance` devolve uma nota coerente.

### Fase 4 — Fim de música

Estática, rápida de fazer, fecha o ciclo e deixa o app demonstrável.

### Fase 5 — Configurações

Formaliza o que a Fase 2 prototipou, com persistência por dispositivo.

### Fase 6 — Biblioteca

Primeira tela que depende do servidor. A partir daqui o back-end precisa ter
FastAPI e catálogo de pé.

### Fase 7 — Fila de sessão, QR e página dos convidados

### Fase 8 — Ranking

---

## 7. Especificação das telas

### 7.1 MicTestScreen (perto)

Duas colunas. Esquerda: seletores e sliders. Direita: medidores ao vivo.

| Elemento | Dado | Observação |
|---|---|---|
| Combo de entrada/saída | `sd.query_devices()` | Mostrar a latência reportada ao lado |
| LevelMeter | `rms` a 60 Hz | Barra vertical, vira `neon-red` ao clipar |
| Nota ao vivo | `f0`, `midi`, `cents` | `mono`, tabular |
| Mini pista | últimos 3 s | Mesmo componente `PitchLane`, sem referência |
| Aferição de ruído | 3 s de silêncio | Contagem regressiva visível, depois sugere o limiar |
| Calibração | `stream.latency` + slider | Mostrar o total compensado em ms |

Aviso fixo e visível: **use fone de ouvido**. Não é rodapé discreto.

### 7.2 PerformScreen (TV)

É a tela mais importante do app. Layout de cima para baixo:

```
┌──────────────────────────────────────────────────────┐
│  Nome do cantor          Música / Artista     03:12  │   topo, 10%
├──────────────────────────────────────────────────────┤
│                                                      │
│   PISTA DE AFINAÇÃO                                  │   50%
│   barras da referência rolando da direita p/ esquerda│
│   trilha do usuário sobreposta                       │
│   linha vertical de "agora" fixa a 1/3 da largura    │
│                                                      │
├──────────────────────────────────────────────────────┤
│        LETRA ATIVA, destaque por palavra             │   30%
│        próxima linha, apagada                        │
├──────────────────────────────────────────────────────┤
│  ████████░░░░  78          combo ×12                 │   10%
└──────────────────────────────────────────────────────┘
```

Decisões:
- A linha de "agora" fica a **um terço** da largura, não no centro. A pessoa
  precisa ver mais do que vem do que do que passou
- O indicador do usuário tem rastro curto, de uns 800 ms, que desaparece
- A pontuação sobe com interpolação suave, nunca salta
- Acerto sustentado dispara brilho crescente na barra. É a recompensa principal
- Contagem 3, 2, 1 antes da música e na volta da pausa (desde 23/12/2026). O
  plano era só uma barra nos compassos de introdução, mas em 7 das 40 músicas a
  letra começa antes dos 2 s
- No "prepare-se" da introdução, a primeira linha da letra já aparece, embaixo da
  barra
- Chamar outra pessoa com música tocando ou em pausa pergunta antes de cortar, com
  "Deixar cantar" selecionado. Pelo celular, a pergunta aparece no celular

Estados a tratar: carregando pacote, aguardando início, tocando, pausado, som que
parou, finalizando, erro de dispositivo.

"O som parou" é uma pausa em âmbar, com o que conferir e os mesmos botões: Continuar,
Encerrar e ver nota, Recomeçar. Texto de erro diz o que houve e o que fazer, em
português (`engine/plain.py`); nunca a mensagem crua da biblioteca.

### 7.3 ResultScreen (TV)

Revelação em sequência, com ritmo:

1. Pontuação total conta de 0 até o valor, em 600 ms, com `OutBack`
2. Afinação, ritmo, estabilidade e cobertura aparecem como barras, escalonadas
   em 80 ms. Dinâmica conta na nota e não aparece
3. Comparação com o melhor da pessoa naquela música
4. Posição no ranking da sessão
5. Botões: cantar de novo, próximo da fila, ver detalhe

O detalhe abre as cinco notas mais desafinadas com o instante de cada uma,
vindas de `per_note`.

Se `heard_speaker` vier verdadeiro, a nota vale e leva um sinal, o mesmo do
ranking. Diga isso com clareza e sem acusação: "O microfone ouviu a caixa: a nota
vale, com este sinal no ranking".

Na dupla, se um microfone não trouxe som nenhum, a nota é só de quem foi ouvido: a
outra pessoa aparece como "sem nota", uma linha diz de quem é o microfone mudo, e ela
não entra no ranking.

### 7.4 LibraryScreen (perto)

Grade de `SongCard`. Cada cartão: banner, título, artista, duração,
`StateBadge` e dificuldade.

Estados do `StateBadge`, vindos de `jobs.song_progress()`:

```
processando 40%   neon-amber,  barra de progresso
sem letra         neon-amber,  dá para cantar, mas a letra não aparece
pronta            neon-cyan,   brilho suave
falhou            neon-red,    com a mensagem e botão de tentar de novo
```

Busca única no topo, que aceita nome **ou link**, roteada pelo `url_patterns`
dos providers. Resultados remotos aparecem junto dos locais, com selo de fonte e
de licença.

Ao lado da busca, **Ordenar por**: Artista (padrão), Título ou Recentes, que são
as que entraram há menos tempo. A escolha fica salva. Acento e letra minúscula não
contam na ordem. Em "Buscar na internet" os três botões não aparecem.

Arrastar arquivos na janela inicia upload em lote, com fila e retomada visíveis.

Manutenção fica fora desta tela, em Configurações > Músicas: **atualizar
biblioteca**, **preparar todas as músicas** e **sílabas em todas**.

### 7.5 QueueScreen (TV, fica entre as músicas)

```
┌─────────────────────────────┬────────────────────┐
│  PRÓXIMO                    │                    │
│  ┌───────────────────────┐  │    [ QR CODE ]     │
│  │ Maria                 │  │                    │
│  │ Música / Artista      │  │  192.168.1.50:8080 │
│  └───────────────────────┘  │  código: A7K2M9    │
│                             │                    │
│  na fila                    │  Escaneie para     │
│  2. João    · processando   │  entrar na fila    │
│  3. Ana     · pronta        │                    │
└─────────────────────────────┴────────────────────┘
```

O QR precisa ser grande: vai ser escaneado de longe, em ambiente escuro. Mínimo
de 320px com margem branca generosa. O endereço em texto embaixo, legível, para
quem não conseguir escanear.

Arrastar reordena. Deslizar remove. A tela do notebook é a autoridade.

O cartão PRÓXIMO tem dois botões: **Chamar para cantar** e, com mais gente na fila,
**Passar a vez**, que põe quem vem depois na frente.

### 7.6 SettingsScreen (perto)

Abas: Microfone, Áudio, Músicas, Rede, Sobre. Músicas começa pelo cartão "Cuidar
da biblioteca".

Tudo que está na seção 7.1 mais:
- Volume do instrumental, do guia vocal e do monitoramento
- Transposição e andamento
- Aviso de latência quando o monitoramento por software passar de 15 ms, com a
  recomendação de fone aberto ou monitoramento por hardware
- Endereço do servidor e estado da conexão Tailscale

### 7.7 RankingScreen (perto ou TV)

Abas geral e por música. Pódio para os três primeiros, lista para o resto.
Melhor nota, não média. A que foi cantada com o microfone ouvindo a caixa de som
vale e aparece com um sinal, explicado no rodapé. Notas zeradas por quem organiza
não aparecem.

### 7.8 Página dos convidados (celular, HTML)

Três telas, sem framework:

1. **Entrar**: campo de nome. Casamento aproximado sugere perfis existentes
2. **Buscar**: campo único, resultados com selo de estado, botão de pôr na fila
3. **Minha fila**: o que a pessoa pediu, com progresso, e seletor de tom

Era o plano. Em 23/12/2026 são seis abas na barra de baixo: Músicas, Baixar, Fila,
Controle (com PIN), Ranking e Feedback. No Feedback qualquer pessoa escreve, com ou
sem nome, e ler pede o PIN toda vez. Os seis nomes cabem em uma linha a partir de
320 px de largura; uma sétima aba não cabe.

Restrições: máximo de 3 músicas pendentes por pessoa, token de sessão na URL,
funciona em HTTP simples porque não usa microfone.

Visual: mesma paleta, adaptada para toque. Alvos de no mínimo 48px. Deve abrir
rápido em celular ruim e em rede ruim.

---

## 8. Requisitos não funcionais

| Requisito | Alvo | Como verificar |
|---|---|---|
| Taxa de quadros na execução | 60fps constante | `QSG_RENDER_TIMING=1`, sem quadro acima de 16 ms |
| Latência do áudio ao visual | < 50 ms | Calibração mede; o visual não pode acrescentar mais que um quadro |
| Thread de áudio | zero alocação no callback | Só copiar para a queue |
| Abertura do app | < 2 s | |
| Início da música | instantâneo após pré-carregar | Nada de streaming progressivo |
| Legibilidade na TV | ler a 4 m | Teste de verdade, afastando-se da tela |

---

## 9. O que não fazer

- **Não analise áudio no callback.** Só copiar e sair
- **Não emita sinal Qt a 100 Hz.** Agregue para 60
- **Não redesenhe a pista inteira a cada quadro.** As notas da referência são
  estáticas; anime a translação
- **Não duplique `scoring.py` nem `yin.py`.** Importe de `shared/`
- **Não anime decoração durante a música**
- **Não ligue cancelamento de eco, supressão de ruído nem ganho automático** na
  captura. O AGC mata a dimensão de dinâmica e a supressão de ruído deforma o
  contorno de altura
- **Não salve configuração de áudio globalmente.** Por dispositivo
- **Não use texto abaixo de 24px nas telas de TV**
- **Não dependa só de cor** para indicar acerto
- **Não comece pela tela bonita.** A tela de teste de microfone primeiro

---

## 10. Primeira entrega sugerida

Fases 1 e 2 juntas: fundação mais tela de teste de microfone funcionando de
verdade, com áudio real.

Isso prova a parte difícil (captura, detecção e desenho fluido) num escopo
pequeno, sem depender de servidor, de letra, de pontuação ou de fila. Se isso
ficar bom, o resto é composição.
