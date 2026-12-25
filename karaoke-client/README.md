# karaoke-client

Cliente nativo (PySide6 + QML). Plano completo em `../karaoke-docs/FRONTEND.md`.

**Estado:** Fases 1 a 8 prontas, as de 4 a 8 em **modo local**. Fundação,
teste de microfone (validado com voz real), execução com letra sincronizada,
fim de música, configurações, biblioteca, fila com QR e página dos convidados,
e ranking.

**Modo local:** o servidor ainda não tem API HTTP. Biblioteca, cantores,
performances e fila ficam em `data/karaoke.db`, criado com o **mesmo**
`karaoke-server/db.py` (mesmo esquema). A página dos convidados é servida pelo
próprio app (aiohttp, porta 8080). Quando a API existir, `engine/library.py`
vira cliente HTTP com os mesmos métodos e as telas não mudam.

## Rodar

```powershell
E:\karaoke\.venv-client\Scripts\python.exe E:\karaoke\karaoke-client\main.py
```

| Opção | Efeito |
|---|---|
| `--demo` | Voz sintética no lugar do microfone |
| `--autostart` | Abre o microfone ao iniciar |
| `--screen mic\|perform\|...` | Abre direto numa tela |
| `--screenshot arq.png --after 3` | Salva a janela e fecha |
| `--package PASTA` | Pacote preparado; padrão `E:\karaoke\preparado` |
| `--play` | Carrega o pacote e começa a tocar |
| `--singer NOME` | Nome de quem canta, com `--play` |
| `--db ARQ` | Banco local alternativo (testes) |
| `--port N` | Porta da página dos convidados (padrão 8080) |
| `--no-guests` | Não abre a página dos convidados |
| `--server IP:PORTA` | Usa a biblioteca do desktop pela rede (Tailscale); `--server ""` força o modo local. Sem a opção, vale o último usado |
| `--offline` | Não consulta a internet (capas, busca) |

Na execução: `Espaço` pausa e continua, `Enter` começa, `Esc` pausa, `[` e `]`
movem a letra 50 ms (salvo por música). Com
`--demo`, o "cantor" é a voz original da música e nada é gravado.

Atalhos: `Ctrl+1` a `Ctrl+7` trocam de tela, `F11` alterna tela cheia.

## Fases 4 a 8 (modo local)

| Tela | O que faz |
|---|---|
| Fim de música | Abre sozinha ao acabar. Total conta em 600 ms (OutBack), quatro barras escalonadas em 80 ms (a dinâmica conta na nota e não aparece), comparação com o melhor da pessoa na música, posição no ranking da festa, botões cantar de novo / próximo da fila / ver detalhe (cinco notas mais desafinadas, com instante, seta e cents). Microfone ouvindo a caixa de som: a nota vale, com um sinal aqui e no ranking. Demonstração não grava. |
| Biblioteca | Pacotes de `E:\karaoke\preparado` e `E:\karaoke\pacotes\*`. Busca sem acento por título ou artista. Cartão com selo de estado, duração e extensão vocal medida. Cantar agora ou pôr na fila. Áudios em `E:\karaoke\musicas` ainda não preparados aparecem com "Preparar", que roda o `prepare.py` com o `.venv-server` (só nesta máquina, uma música por vez). Arrastar arquivos na janela copia para `musicas\` e prepara. |
| Fila e QR | Próximo em destaque, fila com arrastar para reordenar e deslizar para remover. QR de 380 px com margem branca, endereço e código da festa em texto. "Começar festa nova" pede confirmação, troca o código e zera fila e ranking da festa. Com a festa aberta há mais de 12 h, o app pergunta ao abrir se é uma festa nova. |
| Página dos convidados | `http://IP:8080/?s=CODIGO`. HTML puro, cerca de 13 KB pela rede, sem nada externo. Entrar (sugere perfis parecidos: "joao" acha "João"), buscar e pedir, minha fila (quantas pessoas antes, atualiza a cada 5 s). No máximo 3 pendentes por pessoa. Código errado: 403. |
| Configurações | Microfone (mesmos dispositivos, gate e latência da tela de teste, salvos por dispositivo), Áudio (volume do instrumental e do guia vocal), Rede (estado da página dos convidados, IP local, Tailscale, código; endereço do servidor guardado para quando houver API), Sobre. |
| Ranking | Geral e por música, recorte "esta festa" ou "sempre". Um ranking por nível de dificuldade, com a opção "Todos juntos". Pódio com o número da posição (não só cor) e lista. Melhor nota; a cantada com caixa de som vale e leva um sinal. |

Extensão vocal no cartão: semitons do percentil 2 ao 98 das notas, um fato
medido. As faixas "fácil / média / difícil" (até 12, até 18, acima) são
escolha minha, não calibradas.

## Testes

```powershell
E:\karaoke\.venv-client\Scripts\python.exe E:\karaoke\karaoke-client\test_client.py
```

341 verificações, em partes que rodam ao mesmo tempo (cerca de 1 min).
`test_client.py fila pin` roda só as partes pedidas. Motor de captura a 44,1 e 48 kHz: altura, histórico, aferição
de ruído, nota sustentada firme e tremida, recusa sem voz, gate em execução.
Execução inteira do pacote real, 8x mais rápida, com a voz original como
cantor: todas as notas julgadas, clock alinhado, sem erro de oitava, sem falso
alarme de caixa de som, demonstração não grava arquivo, letra em ordem e
dentro da música. Capas, busca e download sem internet (respostas falsas das
fontes): capa do ao vivo e não a de estúdio, falha registrada sem insistir,
fonte quebrada vira aviso, faixa sem autorização não baixa, nome e origem do
arquivo baixado.

## Ambiente

`E:\karaoke\.venv-client`, Python 3.13, sem torch: PySide6, sounddevice,
soundfile, numpy, scipy, aiohttp, qrcode.

`scoring.py` e `yin.py` vêm de `E:\karaoke\shared` via `engine/paths.py`.
**Nunca copie esses arquivos para cá.**

## Decisões desta entrega

- **Atualização da tela presa ao vsync** (`FrameAnimation` em `Main.qml`), não
  a um QTimer de 16 ms. Medido num monitor de 144 Hz: com QTimer, 23% dos
  quadros saíam com 21 ms (o ritmo alternava 2 e 3 vsyncs e o movimento
  tropeçava). Com vsync: mediana 6,9 ms, máximo 8,8 ms, zero acima de 20 ms.
  O tique da ponte custa 0,6 ms. Continua sendo um sinal por quadro de vídeo,
  nunca por quadro de áudio.
- **Taxa de amostragem do dispositivo**, não 44,1 kHz fixo. O WASAPI em modo
  compartilhado recusa outra taxa (o microfone do Astro A50 só abre a 48 kHz).
  O hop vira `sr // 100`, mantendo 10 ms, e a janela do YIN escala junto.
- **Dispositivos agrupados por API** (WASAPI, MME...). O PortAudio lista o
  mesmo aparelho até quatro vezes.
- **Configuração por dispositivo** em `settings.json`: o gate por microfone, o
  ajuste fino de latência por par entrada/saída. A chave é API + nome, porque
  o índice muda quando se pluga outro aparelho.
- **Fontes:** Inter e Archivo Black não estão instaladas; o app cai para
  Segoe UI. Para usar as do plano, coloque os `.ttf` em `qml/fonts/`.

## Execução (Fase 3)

- **Clock mestre:** um único stream duplex. O mesmo callback escreve o
  instrumental e lê o microfone, então a amostra k dos dois nasce no mesmo
  instante. Pausado, o callback manda silêncio e descarta o microfone.
- **Tempo na tela** = posição entregue ao driver menos a latência de saída,
  interpolada entre callbacks para não andar em degraus de 10 ms.
- **Pista:** 492 barras criadas uma vez; por quadro só translada a faixa.
  Medido tocando: mediana 6,9 ms, máximo 9,1 ms, zero acima de 20 ms. Tique da
  ponte 0,4 ms.
- **Duas notas:** a do rodapé é a nota até ali, feita aos poucos pela mesma
  conta do fim (`scoring.combine`), com a dinâmica no valor típico, porque ela
  só se sabe com a música inteira. A do fim é `score_performance`, a mesma do
  servidor, e é a que vai para
  `performance_*.json` no pacote, com `bleed` e `heard_speaker`.
- **Dispositivos:** os escolhidos na tela de teste de microfone. No WASAPI,
  microfone e fone precisam da mesma taxa; o app avisa se não tiverem. O
  instrumental é reamostrado para a taxa do dispositivo no carregamento.
- A tela completa de resultado é a Fase 4; por ora a execução mostra uma
  versão enxuta (nota, cinco dimensões, aviso de caixa de som).

## Letra

`lyrics.json` do pacote, uma linha ativa (grande, acende palavra por palavra)
e a próxima (apagada). A linha entra até 0,6 s antes da primeira palavra, para
dar tempo de ler, mas só depois que a anterior foi cantada inteira. A linha que a verificação não confirmou continua anotada no
`lyrics.json` (`ok: false`), mas a tela não mostra: ninguém na festa sabia o que
o ponto âmbar queria dizer.

Movimento (ajustado depois dos testes reais: "engessada", e depois "passar
pela palavra e ir deslizando até a seguinte"):

- **Varredura contínua** pela linha: dentro de cada palavra o preenchimento
  anda do início ao fim no tempo em que ela é cantada; entre duas palavras
  desliza do fim de uma ao começo da outra durante o intervalo. Uma ponta
  brilhante corre junto. Fim efetivo de cada palavra: no mínimo 80 ms, nunca
  depois do início da seguinte (sem esse teto, uma palavra curtíssima fazia o
  preenchimento saltar ~85 px num quadro).
- Simulado nas 52 linhas a 144 quadros/s: nenhum recuo, 99% dos quadros
  avançam até 7 px, pior caso 28 px (palavra que o alinhamento mediu com
  duração curtíssima).
- **Troca de linha** em 280 ms: a cantada sobe e some, a próxima sobe
  crescendo para o lugar dela, a nova próxima aparece por baixo. Numa pausa
  longa, a linha cantada esmaece.
- Tudo ligado ao tempo do áudio, como manda a regra da tela de execução.
  Medido tocando: mediana 6,9 ms por quadro, máximo 9,2 ms.

## Achado sobre a pontuação

Tocando a música com a **própria voz original** (o vocal separado pelo Demucs)
no lugar do microfone, a nota final sai **59**: afinação 81, ritmo 46,
estabilidade 36, dinâmica 94, cobertura 92. Igual a 44,1 e 48 kHz, com o clock
alinhado (deslocamento de 0,01 s), então não é o cliente.

Ou seja: o cantor original tiraria 59. Ritmo e estabilidade estão rígidos
demais para voz real (vibrato, ornamentos, gravação ao vivo). É exatamente a
pendência de calibração do `PROJETO.md`, agora com um número de referência.
A estimativa ao vivo do rodapé dá 73 na mesma situação, então hoje a nota cai
na tela final. (Desde 23/12/2026 o rodapé usa a mesma conta da nota do fim.)

**Atualização (22/12/2026):** o ritmo estava errado, não só rígido. Ele
comparava notas ligadas com o ataque de uma vizinha. Corrigido na versão 2 da
nota (`PROJETO.md`, seção 7): a mesma voz original passou de 60,3 para 65,8 no
Muito difícil, 83,3 para 85,6 no Médio e 93,2 para 94,0 no Muito fácil.

## Microfone ouvindo a caixa (10/12/2026)

A primeira tentativa real com letra tirou 2,9. Investigado: o microfone
captou o instrumental, não uma voz seguindo a melodia (correlação com a
melodia 0,00; mesma nota do instrumental em 25% dos instantes contra 5 a 10%
por acaso; "voz" em 65% dos trechos sem canto). O detector por volume
(`speaker_bleed_ratio`) deu 0,106 e deixou passar, porque o volume do forró
quase não varia.

Novo detector pela nota, `scoring.speaker_bleed_pitch`: nos trechos sem
vocal, quantas vezes o microfone está na mesma nota do instrumental, menos o
acaso (instrumental deslocado 3 a 7 s). Medido:

| Caso | Excesso |
|---|---|
| Voz original como cantor | 0,075 |
| Voz original cantarolando nas pausas (sintético) | 0,015 |
| Tentativa real com a caixa vazando | 0,243 |
| Voz + caixa a 10% | 0,296 |
| Microfone só na caixa | 0,965 a 1,0 |

Limite 0,15. A nota final leva o sinal se o volume **ou** a nota acusarem
(`speaker_reasons` diz qual). Durante a música, `BleedWatch` faz a mesma conta
com contadores e, depois de 3 s de "voz" em trecho sem canto, mostra o aviso
"O microfone ouve a caixa de som. A nota vale, com um sinal.", uma vez por
música, por 6 s. Na repetição da
tentativa real, o aviso apareceria aos 14 s; com a voz original, nunca.

A altura do instrumental fica em `playback_pitch.npy` no pacote: o
`prepare.py` gera, e o cliente calcula e guarda (~5 s, uma vez) se faltar.

Não há ainda uma gravação de alguém cantando de verdade, de fone, para
confirmar o lado honesto com voz real; os casos honestos acima usam a voz
original da música.

## Capas, papel de parede e busca na internet (10/12/2026)

- **Capas automáticas** (`engine/covers.py`): quando a música entra na
  biblioteca, o app procura a capa no MusicBrainz + Cover Art Archive e, se não
  achar, no Deezer (escolha do usuário). Só sai artista e título. Primeiro
  exige o título exato nas duas fontes ("Dengo (Ao Vivo)"); só depois aceita um
  parecido. Sem isso a capa vinha do álbum de estúdio (medido). Fica em
  `banner.jpg` no pacote, com a origem em `banner.json`. Sem capa, não tenta de
  novo por 24 h; o botão "Buscar capas que faltam" (Configurações > Músicas)
  força.
- **Papel de parede:** a capa desfocada atrás da pista e da letra, com
  opacidade ajustável (padrão 30%) e prévia nas Configurações. Fluidez medida
  com ele ligado: mediana 7,0 ms por quadro, máximo 13,3 ms, nenhum acima de
  20 ms.
- **Busca na internet** (Biblioteca > Buscar na internet): Internet Archive
  (sem cadastro, só itens com licença declarada) e Jamendo (precisa do
  `client_id` gratuito do usuário). Ao clicar em Baixar: o arquivo vai para
  `musicas/` como "Artista - Título", com a origem e a licença num
  `.source.json` ao lado; o preparo roda sozinho, já com artista e título para
  achar e sincronizar a letra; a capa vem depois. Os providers são os do
  servidor (`karaoke-server/providers`), usados direto em modo local.
- **Ponta a ponta, real (10/12/2026):** "Xamego" (Luiz Gonzaga, 1958, domínio
  público, 7,2 MB) baixado em 4,4 s, preparado em 61 s, letra do LRCLIB com 72
  de 111 linhas confirmadas, capa do LP original pelo Cover Art Archive.
  Ajustes que saíram desse teste: o Deezer às vezes não acha nada na busca por
  campos e acha na simples (agora tenta as duas); o MusicBrainz responde
  "ocupado" com frequência (agora tenta uma segunda vez); música cuja pasta foi
  apagada sai da lista.
- **Não verificado:** o Jamendo contra a API real (sem `client_id`).

## Dupla, notebook pelo Tailscale e remoção com PIN (10/12/2026)

- **QR no fim da música:** a tela de resultado mostra o QR da página dos
  convidados no canto direito, com o código da festa, sempre que a página está
  no ar.
- **Dupla (dois microfones):** "Cantar agora" e "Pôr na fila" perguntam se são
  1 ou 2 pessoas. O microfone 2 é escolhido em Configurações > Microfone. Cada
  microfone vira uma trilha própria: pessoa 1 em rosa, pessoa 2 em azul, cada
  nota da pista fica na cor de quem cantou melhor. No fim, cada pessoa recebe a
  própria nota (e entra no ranking com ela) e a dupla recebe a **soma** das
  duas (vai até 200). A página dos convidados também aceita o nome da segunda
  pessoa.
- **Microfone que capta o colega:** no fim da música, quando os dois
  microfones têm voz na mesma nota (até 0,5 semitom) e um está 12 dB ou mais
  abaixo do outro, aquele trecho não conta para o microfone mais baixo. Cantar
  junto em uníssono, cada um no seu microfone, não é cortado.
- **Medido em demonstração** (voz original revezando entre os microfones a cada
  10 s, cada microfone ouvindo o colega a -20 dB): 5.409 e 5.565 quadros de
  eco descartados; notas 36 e 33, soma 69 (solo da voz original: 59).
- **Não verificado:** dupla com dois microfones de verdade. O segundo
  microfone usa relógio próprio; a diferença entre placas USB fica em torno de
  0,01 s em 3 minutos pela especificação típica, sem medição aqui.
- **Remover música:** link "Remover" no cartão, com PIN. O PIN fica guardado só
  como resumo (PBKDF2), nunca em texto; troca em Configurações > Músicas; 5
  erros bloqueiam por 60 s o celular que errou. A pasta vai para `E:\karaoke\lixeira` e pode ser
  recuperada; as notas já cantadas continuam no histórico.
- **Modo servidor:** o desktop roda `karaoke-server/api.py` (ver README do
  servidor) e o notebook roda este cliente com `--server 100.x.y.z:8765`. A
  biblioteca, a fila, o ranking, o preparo, as capas e a busca ficam no
  desktop; o notebook baixa cada música uma vez para `data/cache` (WAV viaja
  como Ogg, cerca de 11 MB por música; em FLAC eram cerca de 30) e canta
  localmente, com a nota calculada no notebook. As três próximas da fila são
  baixadas antes da vez.
- **Instalação no notebook:** `karaoke-setup/gerar-pacote-notebook.py` gera
  `dist/karaoke-notebook.zip`; no notebook, extrair e rodar
  `instalar-notebook.ps1 -Servidor 100.x.y.z`.

## Foto dos convidados, prévia e lista na biblioteca (10/12/2026)

- **Foto (opcional):** na página dos convidados, ao entrar com o nome ou em
  "Fila", a pessoa pode tirar uma foto. O celular reduz para 320x320 em
  JPEG antes de enviar. A foto fica só na máquina que serve a página
  (`data/photos`, no notebook quando ele é o cliente), não vai para o servidor
  nem para a internet, e aparece no pódio e na lista do Ranking e na Fila. A
  pessoa remove pela própria página; Configurações > Rede > "Apagar fotos"
  apaga todas (recomendado depois da festa, porque é dado pessoal).
- **Prévia:** clicar num cartão (fora dos botões) toca a música a partir de
  30% da duração, com voz (instrumental e voz tocados juntos, medidos em
  sincronia). Clicar de novo para. Para sozinha ao trocar de tela ou ao começar
  a cantar. A barra "Prévia" ajusta o volume e o alto-falante liga e desliga.
  Toca no dispositivo de som padrão do Windows. No modo servidor, se a música
  ainda não está no notebook, a prévia toca direto do desktop pelo Tailscale.
- **Ranking no celular:** a página dos convidados tem a aba "Ranking" (esta
  festa ou sempre), com as fotos e a própria pessoa destacada. Atualiza a cada
  10 s enquanto a aba está aberta.
- **Blocos ou lista:** botões ao lado da barra de volume; a escolha fica salva.
- **Ordem:** por artista, título ou recentes, ao lado da busca (23/12/2026).

## Letra completa (11/12/2026)

Ver `karaoke-slice/README.md`, seção "Letra completa". No cliente:
- Linhas que começam a menos de 0,6 s uma da outra (voz e coro quase juntos)
  aparecem juntas numa linha só, para nenhuma sumir da tela.
- O cartão da biblioteca avisa "letra: N s de voz sem letra" (acima de 8 s) ou
  "letra não conferida" (feita antes desta versão).
- Link "Letra" no cartão: mostra a cobertura, os trechos sem letra e as linhas
  transcritas; "Refazer automático" ou colar a letra e "Salvar e sincronizar".
  Funciona também no notebook (o servidor refaz a letra).

## Voz no fone, efeitos e dificuldade (11/12/2026)

- **Retorno do microfone:** `engine/voicefx.py`, chamado pelo callback do
  `Player` (stream duplex). O fone recebe música + voz; a fila da nota recebe
  o microfone cru, então eco e afinador nunca mudam a pontuação. Dupla: o mic 2
  entra no retorno por uma fila curta (até 40 ms).
- **Eco de estúdio:** seis filtros pente (30 a 45 ms) com abafamento e um eco
  curto de 110 ms. **Afinador:** cromático, linha de atraso com duas leituras
  cruzadas, altura vinda do detector da sessão; soma ~10 ms ao retorno.
  Medido: entrada 40 cents acima sai a 5 cents do semitom; 0,18 ms por bloco.
- **Reforço automático** (ligado por padrão): o microfone USB do usuário
  chegou com a voz entre -44 e -37 dB, uns 30 dB abaixo da música, e o retorno
  quase não se ouvia. Leva a voz para -18 dB (ganho máximo +30 dB), com portão
  de ruído abaixo de -56 dB para não virar chiado.
- Atraso do retorno em Configurações > Áudio: medido no último dispositivo
  aberto (com o mic USB e a caixa KG272, ~64 ms) ou estimado; acima de 25 ms
  aparece aviso. **Não testado cantando com o retorno ligado.**
- **Dificuldade:** `shared/scoring.py`, `DIFFICULTIES` e `config_for()`. Quem
  nunca escolheu começa no Muito fácil (desde 23/12/2026).
  Muito difícil é a régua original. Gravada na coluna `performances.difficulty`
  e mostrada no fim da música e no ranking. O ranking não separa os níveis.
- **Prévia da biblioteca:** era cortada a cada mudança de estado do player
  (comparava com "idle", que não existe). Agora toca no mesmo fone do karaokê e
  com curva de volume mais alta.

## Ajustes de 11/12/2026 (madrugada)

- **Referência sem instrumento vazado:** `scoring.drop_weak_voice` tira os
  quadros em que a trilha de voz está 40 dB abaixo do normal da música (ali o
  detector media o instrumento). Aplicado ao carregar o pacote, então vale para
  as músicas já preparadas; o `prepare.py` também já grava assim. Medido: 2 a
  18% das notas por música (Xamego 614 -> 494 notas).
- **Linha da voz mais estável na tela** (`engine/smooth.py`): mediana de 5
  quadros, correção de pulo de oitava, espera de 40 ms antes de um salto
  (desde 23/12/2026) e média móvel. Só o desenho; a nota usa a
  altura crua. No teste: tremido de 0,33 para 0,14 semitom.
- **Abre na Biblioteca.**
- **Zerar ranking** (tela Ranking, pede o PIN de remover música): as notas
  viram "recusadas" com a data e saem de todos os rankings; nada é apagado.

## Ícones: só vetores (11/12/2026)

Regra do projeto: nenhum emoji nem símbolo de fonte como ícone. No app, use
`qml/components/Icon.qml` (`Icon { name: "mic"; color: ...; size: 20 }`; os
desenhos ficam no próprio arquivo, grade 24x24). Nas páginas HTML, SVG
embutido com `currentColor`. O teste "nenhum emoji como icone" falha se algum
voltar. O sustenido das notas (Dó♯) é escrita musical e fica.

## Renomear música e capas (11/12/2026)

- Na biblioteca, cada música pronta tem "Letra · Renomear · Remover" numa linha
  própria. Renomear pede nome, artista (opcional) e o PIN; grava no banco e no
  `meta.json` do pacote, com `name_locked`, para "Atualizar biblioteca" e a letra
  refeita não trocarem o nome de volta. Funciona no modo servidor
  (`rename_song` liberado no RPC do `api.py`).
- Capas: aparecem inteiras (sem corte), sobre um fundo da própria capa
  desfocada, com os cantos de cima arredondados como o cartão.

## Volume, próxima pessoa, deixa de solo, tom e fim de música (11/12/2026)

- **Volume nivelado** (`shared/loudness.py`): cada instrumental é medido
  em LUFS (norma ITU-R BS.1770, a mesma dos serviços de streaming) e tocado
  no alvo de -14 LUFS, sem passar do pico de 0,97. A medida fica em
  `loudness.json` no pacote; a prévia da biblioteca usa o mesmo ganho.
  Medido na biblioteca: a diferença entre a música mais baixa e a mais alta
  caiu de 6,5 dB para 2,1 dB (as duas que sobram mais baixas são limitadas
  pelo pico).
- **"A seguir"** no canto de cima durante a música, com a próxima pessoa da
  fila (e a dupla). Nos últimos 20 s fica em destaque.
- **Deixa depois de solo longo** (`solo_cues`, intervalos de 8 s ou mais sem
  voz): 5 s antes da volta aparece "volta a cantar" com quatro pontos que
  apagam e uma barra que enche, sem esconder a letra.
- **Ajuste de tom** (`shared/keyshift.py`): botões − e + (ou as teclas
  - e +) na tela de chamada, antes de começar, até 6 semitons para cima ou para baixo. O
  instrumental muda de tom sem mudar o andamento (vocoder de fase com
  travamento de fase, só numpy e scipy), e a referência e as notas andam
  junto, então a nota continua justa. A primeira vez em cada tom leva
  alguns segundos (cerca de 4 s para 2:40 de música no desktop); depois
  fica em `tom/` dentro do pacote. O tom é lembrado por pessoa e música e
  aparece no fim da música. Conferido contra o librosa: mesmo ritmo
  (atraso 0) e voz real deslocada 2,01 semitons para +2.
- **Fim da música**: rufar de tambores de 2,4 s enquanto a nota conta na
  tela; a nota trava junto com o prato, com um clarão rápido e a nota
  pulsando, e então entram a frase de efeito, a vinheta da faixa da nota e
  os aplausos. Nota a partir de 60 ganha confete (retângulos e círculos
  vetoriais). Os sons são gerados pelo próprio app (`engine/sfx.py`,
  nenhum arquivo de som de terceiros) e ficam em `data/sfx/`. Desliga em
  Configurações > Fim da música; sem som, a nota conta no tempo curto de
  antes.

## Fila da festa, histórico, foto no resultado e zerar ranking (11/12/2026)

- **Fila da festa**: a fila é uma só para todos. Na TV ("Fila e QR") e no
  celular (aba "Fila") aparecem quem está **cantando agora**, os
  **próximos** na ordem e quem **já cantou**. No celular, os pedidos da
  própria pessoa ficam destacados com "você".
- **Quem canta agora sempre aparece**: chamar da fila, "Cantar agora" pela
  biblioteca e "Cantar de novo" marcam a pessoa como cantando
  (`Library.start_singing`). Se a pessoa já tinha pedido a mesma música, o
  pedido dela é usado; quem estava cantando e não terminou passa para "já
  cantou". Desde 23/12/2026, quem foi chamado e ainda não tinha começado volta
  para a fila. Antes, quem cantava aparecia como "próximo".
- **Limpar histórico**: botão em "Fila e QR". Tira da fila quem já cantou e
  as removidas, sem mexer nas notas nem no ranking
  (`Library.clear_history`).
- **Foto no resultado**: a foto da pessoa (ou a inicial, se não tiver) ao
  lado do nome no fim da música; na dupla, as duas.
- **Zerar ranking**: agora é um botão visível na tela de Ranking, "Zerar
  ranking (PIN)". Continua pedindo o PIN.

## Trecho instrumental, volta da pausa, foto na fila e nível mais fácil (12/12/2026)

- **Trecho instrumental**: em solo de 8 s ou mais, a letra cantada some e
  aparece "trecho instrumental" com uma barra do quanto falta e a próxima
  linha da letra. Nos últimos 4 s vira "volta a cantar", em âmbar, com quatro
  pontos que apagam um por segundo. Em pausas curtas, a linha que acabou fica
  mais apagada que antes.
- **Volta da pausa**: "Continuar", `Espaço` ou `Enter` mostram uma contagem
  3, 2, 1 antes do som voltar. `Espaço` ou `Esc` cancelam. Desde 23/12/2026
  vale também para começar a música.
- **Foto na fila**: quando um convidado pede música pelo celular, a TV mostra
  por alguns segundos um cartão no canto com a foto (ou a inicial), "entrou na
  fila", a música e o lugar na espera. A fila do celular agora mostra a foto
  de cada pessoa (a página só recebe se a pessoa tem foto; a imagem vem de
  `/api/photo`).
- **Níveis**: novo **Muito fácil**; Difícil, Médio e Fácil ficaram mais
  tolerantes. Do Médio para baixo, nota cantada uma oitava acima ou abaixo
  conta como certa (`ScoringConfig.fold_octaves`) e o acerto ao vivo exige
  menos tempo de voz na nota (`live_min_coverage`). Valores escolhidos por
  simulação com cantores sintéticos, **não calibrados com voz real**. Médias
  simuladas de um cantor amador: Médio 50, Fácil 68, Muito fácil 80 (antes,
  no Fácil, 53). Muito difícil continua a régua original.
- **Download pelo celular**: sem mudança (continua só pela API do YouTube
  nesta máquina).

## Controle remoto pelo celular e "Preparar todas as músicas" (14/12/2026)

- **Controle remoto**: aba **Controle** na página dos convidados (o mesmo QR).
  Pede o PIN do karaokê uma vez por celular; depois o celular fica liberado
  até o app fechar (`/api/remote/unlock` devolve uma chave guardada só na
  memória do app). Sem a chave, os comandos são recusados.
  - **Atalhos**: mostra o que a TV está exibindo e a música (tempo e quem vem
    a seguir); Começar, Pausar, Continuar (com a contagem 3, 2, 1), Encerrar e
    ver nota, Recomeçar, Tom − e + antes de começar, Chamar o próximo; buscar
    música e "Cantar agora" ou "Pôr na fila" com o nome de quem canta; botões
    para trocar a tela da TV.
  - **Setas**: cima, baixo, esquerda, direita, OK e Voltar. As setas movem uma
    seleção (contorno branco) entre os botões da tela da TV, pelas bordas,
    como controle de TV; o menu lateral e o conteúdo são colunas separadas;
    listas e grades rolam sozinhas; com uma janela aberta, a seleção fica
    nela. OK aperta. Voltar pausa a música, fecha a janela aberta ou volta
    para a Biblioteca. "Escrever no campo selecionado" põe o texto do celular
    no campo da TV (busca, nome de quem canta).
  - No app: `GuestServer.remote` (rotas `/api/remote*`), `AppBridge._Remote`,
    `AppBridge._on_remote` e, no QML, `Main.qml` (`onRemoteCommand`,
    `remoteNav`, `remoteOk`).
  - A página agora vai comprimida (cerca de 10 KB pela rede).
- **Preparar todas as músicas** (Configurações > Músicas): no notebook ligado ao
  servidor, baixa todas as músicas para cá de uma vez, para o primeiro play não
  esperar download; nos dois modos mede o volume que faltar. Pula o que já está
  pronto. Medido no desktop: a primeira carga de uma música local leva ~1,5 s
  (a demora grande era o download no modo servidor). **Não testado no modo
  servidor** com a biblioteca inteira (as 39 músicas somam cerca de 430 MB,
  estimados a partir de 6 medidas).

## Zerar o ranking pela página do QR (14/12/2026)

- Na aba **Ranking** do celular, no fim da lista: "Zerar ranking (quem
  organiza)". Pede o PIN do karaokê **toda vez** (mesmo com o Controle já
  liberado) e uma confirmação. Tira as notas do ranking desta festa e do
  geral; como no botão do computador, nada é apagado: as notas ficam no banco
  marcadas como recusadas, com a data.
- Rota `POST /api/ranking/reset` `{s, pin}` (`_Remote.reset_ranking`), que usa
  o mesmo `reset_ranking` da tela do computador; no modo servidor vale para o
  banco do servidor. PIN errado conta para o bloqueio de 5 tentativas.
- Teste novo da página: cada aba fechada e o menu de baixo fora delas.

## Letra como karaokê de verdade nas pausas (14/12/2026)

- A linha cantada **some** logo depois de acabar quando a próxima demora 3 s
  ou mais (antes ficava apagadinha na tela). No fim da música também some.
- Uns 4 s antes da voz voltar, a próxima linha entra no lugar da ativa, sem
  encher, com **quatro bolinhas** em cima do começo dela; uma apaga por
  segundo e ela só começa a encher quando a voz entra.
- Pausa de 8 s ou mais: a tela da letra fica vazia (nem a próxima aparece)
  até a contagem. O aviso "trecho instrumental" sai um pouco antes, para não
  ficar por cima da linha que volta.
- Tudo em `qml/components/LyricBlock.qml` (`pauseGap`, `lead`, `longGap`,
  `preroll`, `countdown`) e no painel `cue` de `PerformScreen.qml`.
- A busca da letra também mudou (nome sujo de vídeo, outra gravação conferida
  pela voz): ver `karaoke-slice/README.md`, "Busca da letra mais esperta".

## Controle pelo QR: aba "Mixagem" (14/12/2026)

- No Controle da página do QR (o mesmo PIN), ao lado de "Atalhos" e "Setas",
  a aba **Mixagem** tem as barras de mic e áudio dos Ajustes da TV, com os
  mesmos limites e textos: Instrumental, Guia vocal, Retorno do microfone
  (liga e desliga e volume até 200%), Reforço automático, Eco, Afinador,
  Prévia da biblioteca (liga e desliga e volume), Limiar de silêncio e Ajuste
  fino de latência (mostra a latência total).
- Muda na hora, até no meio da música, e fica guardado como se mexesse na TV.
  Eco, afinador e reforço ficam apagados com o retorno desligado, como na TV;
  mexer no volume do microfone liga o retorno.
- A barra manda no máximo um valor a cada 150 ms enquanto é arrastada; o
  valor da TV volta a aparecer 1,5 s depois de soltar (outra pessoa ou a
  própria TV pode ter mexido).
- Por dentro: comando `mix` do controle (`{name, value}`), aplicado em
  `AppBridge._remote_mix` com os limites de `MIX_RANGES`; o estado vai em
  `/api/remote/state` no campo `mix`.

## Legenda de karaokê: sílaba por sílaba em toda música (14/12/2026)

- A legenda da execução é montada **por sílaba** em todas as músicas
  (`LyricBlock.qml`, componente `Piece`; linhas montadas por
  `perform_bridge.add_pieces` com `shared/syllables.py`):
  - cada sílaba acende (branco para magenta) no tempo em que é cantada; a
    sílaba cantada **pula** um pouco e brilha;
  - **nota segurada** (voz por 0,6 s ou mais na sílaba): um traço depois da
    sílaba, do tamanho da duração, que enche enquanto a nota dura. A sílaba
    acende rápido (ataque) e o traço segue até a voz parar;
  - **melisma** (várias notas na mesma sílaba): o traço vem partido, um pedaço
    por nota, com o corte na troca de nota (vibrato não conta);
  - **respiro**: tique âmbar depois da palavra onde a voz original fica calada
    0,25 s ou mais.
- Sem o botão "Sílabas", o tempo de cada sílaba sai na hora: as primeiras
  trocas de nota da voz original dentro da palavra viram o começo das sílabas;
  sem notas suficientes, reparte pelas letras e encaixa na nota mais perto.
  Com o botão, vale o tempo medido na voz (mais preciso).
- Medido nas músicas: God Is 347 sílabas (19 seguradas, 14 com melisma);
  The Cure 456 (60 seguradas); Exaltasamba "Separação" 456 (31 seguradas).
  Montar a linha leva menos de 0,6 s por música, uma vez ao abrir.
- O brilho da sílaba cantada é uma cópia translúcida do texto, sem efeito de
  camada: o efeito de camada não aparecia nas capturas sem placa de vídeo.

## Letra sílaba por sílaba: botão "Sílabas" (14/12/2026)

- A música baixa como antes. No cartão da biblioteca (grade e lista), o link
  **Sílabas** mede o tempo de cada sílaba na voz (uns 10 a 30 s). O cartão
  mostra "medindo as sílabas..." e depois **Sílabas: ativas**, em violeta.
- **Sílabas em todas** (Configurações > Músicas, junto de "Preparar todas as
  músicas") faz o mesmo em todas as músicas com letra que ainda não têm
  sílabas. Uma por vez na placa de vídeo (as outras ficam "na fila"); o botão
  mostra "Sílabas 3 de 30" enquanto anda. Pode clicar de novo depois: o que já
  tem sílabas é pulado. Medido: Xamego e Lua Cheia juntas em cerca de 20 s.
- Na tela da música o preenchimento passa a andar sílaba por sílaba: a nota
  segurada enche devagar, a rápida enche rápido. O tempo das palavras não
  muda. Música sem sílabas medidas continua como antes.
- No modo servidor a medida roda no servidor (`POST /api/lyrics` com
  `syllables: true`). No app: `AppBridge.syllablesFor` e `syllablesAll`
  (fila em `Preparer._lyrics_gpu`); a tela lê `sy` de cada
  palavra (`perform_bridge.display_lines`, `LyricBlock.sylFill`).
- Detalhes da medida: `karaoke-slice/README.md`, "Letra sílaba por sílaba".

## Letra: "Buscar outra versão" (14/12/2026)

- No editor **Letra** (cartão da música), o botão **Buscar outra versão** lista
  as letras que o LRCLIB tem para a música: gravação de estúdio, ao vivo e de
  outros cantores. Cada uma mostra álbum, duração, se tem tempos, as duas
  primeiras linhas e quanto **bate com a voz** ("bate", "bate em parte" ou
  "não bate: outra música?"). A em uso vem primeiro, com contorno. **Usar
  esta** refaz a letra com ela (30 s a 2 min) sem mudar o nome da música.
- Era para ser o Vagalume, mas a API dele estava fora do ar (erro 503) em
  14/12/2026; dá para acrescentar depois se voltar.
- No modo servidor tudo roda no servidor: `GET /api/lyrics/versions?song_id=`
  e `POST /api/lyrics` com `lrclib_id`. No app: `AppBridge.lyricsVersions`,
  `lyricsVersionsReady`, `useLyricsVersion`; `Preparer.lyrics_versions`.

## Busca e download pelo celular (11/12/2026)

Na página do QR code, a aba **Baixar** (barra de baixo: Músicas, Baixar, Fila,
Controle, Ranking e Feedback). O convidado busca e baixa direto, sem aprovação do anfitrião; a
música vai para o preparo e aparece na aba **Músicas** quando fica pronta. Desde
11/12/2026 a biblioteca e a busca ficam em abas separadas; o nome de quem canta
e o "trocar" ficam no topo.

- Fonte: na primeira versão, só bibliotecas abertas (Internet Archive, itens
  com licença declarada). Ainda em 11/12/2026 o código foi trocado fora desta
  sessão para usar só o YouTube (`OPEN_SOURCES` em `engine/open_library.py`);
  o Internet Archive continua disponível para voltar.
- Limites: 3 músicas por pessoa a cada vez que o app abre, 2 baixando ao mesmo
  tempo, faixas acima de 12 minutos não aparecem. A mesma música pedida por
  duas pessoas baixa uma vez só.
- Modo servidor: o app baixa e envia ao servidor, que prepara.
- Desliga em Configurações > Músicas > "Busca pelo celular".
- Testado de ponta a ponta em 11/12/2026: "The Entertainer" (Scott Joplin,
  domínio público declarado) pedido pelo celular, 4,7 MB baixados em segundos,
  pronto em ~30 s, apareceu na lista como "cantável, sem letra" (piano). Em
  "Seus downloads" o status passa a "pronta" quando a música entra na lista.
- Modo servidor testado em 11/12/2026 (servidor de teste na mesma máquina, com
  o Internet Archive): baixou em 6 s, o servidor preparou e ficou pronta em
  54 s. O teste achou uma falha: com app e servidor dividindo a pasta
  `musicas/`, o app apagava o arquivo que o servidor tinha acabado de receber.
  Corrigido: `ServerClient.upload` devolve onde o servidor guardou e o app só
  apaga a cópia se for outro arquivo.
- Rotas: `GET /api/find`, `POST /api/fetch`, `GET /api/fetches` (todas pedem o
  código da festa).

Também em 11/12/2026: o volume do microfone (quanto você se ouve) fica no topo
de Configurações > Áudio, painel "Sua voz na caixa", de 0 a 200%. E as barras
das notas voltaram na tela da música (o tipo numérico das notas tinha mudado
com a limpeza da referência).

## Teste do uso fora de casa (11/12/2026)

App de verdade em modo servidor, com cache vazio (como notebook novo), ligado a
um servidor de teste no IP do Tailscale deste desktop: 23 de 23 passos ok
(biblioteca, capas, baixar e tocar, fila, celular, ranking, letra, música nova
preparada no servidor, servidor cai e volta). Achados e corrigidos:
- celular não conseguia entrar na fila em modo servidor (argumentos com nome
  não chegavam ao servidor; `_rpc` agora manda `kwargs`);
- encerrar a música logo no início deixava a fila "cantando agora" para sempre;
- com o servidor fora, listas e ações davam erro (agora ficam com a última
  lista e avisam "Sem conexão com o servidor").
Também corrigido: a busca de letra (`karaoke-slice/lyrics.py`) aceitava a
"melhor" entrada do LRCLIB mesmo sem bater (um tom "Tom de Teste" virou "Tom de
Pele", com outra letra e outro nome). Agora o título precisa bater (75% das
palavras que identificam a música) e a duração ficar dentro de 25% ou 30 s;
senão a letra é transcrita da voz. Nas 10 músicas atuais a escolha não mudou.
Não testado: notebook de verdade pela internet. Cada música manda cerca de 11 MB
(áudio em Ogg desde 22/12/2026). A busca do celular aponta para a API do YouTube em
localhost:8090, que não existe no notebook.

## Correções de 22/12/2026

Para desfazer: `E:\karaoke\rollback\2026-12-22-antes-das-correcoes\LEIA-ME.txt`
(só neste computador, fora do repositório).

**Dados**
- Cópia do banco por dia de uso em `data/backup`, as 10 últimas (`Db.backup_daily`).
  A nota é gravada direto no arquivo (`checkpoint`): queda de energia logo
  depois da música não leva a nota.
- "Esta festa" mostra só o que foi cantado nesta festa. Antes juntava notas de
  festas passadas.
- Nome de convidado tem no máximo 40 letras e é sempre tratado como texto, na TV
  e no celular.
- O servidor recusa pedido de alteração vindo de uma página aberta no navegador.

**Queda de internet (modo servidor)**
- A nota fica em `data/pendentes.json` e sobe quando a conexão volta; o
  resultado abre do mesmo jeito.
- Música já baixada toca com o servidor fora. Download é conferido e continua de
  onde parou; arquivo cortado é percebido e baixado de novo.
- Música que não abre volta para a fila, e ninguém perde a vez.
- Um celular lento não segura os outros: com cinco pedidos ao mesmo tempo o
  último esperava 15 s.

**Nota e ranking**
- Ritmo refeito (versão 2 da nota) e um ranking por nível. Um 90 no Muito fácil
  passava na frente de um 58 no Muito difícil.

**Na TV**
- Volume da música e do guia muda na hora, no meio da música.
- Configurações com rolagem em todas as abas. "Procurar aparelhos de novo"
  encontra o microfone plugado com o app aberto.
- A fila rola quando não cabe. "Começar festa nova" pede confirmação.
- Fim de música, fila e ranking encolhem por inteiro em janela menor que
  1440x900 (`components/FitScreen.qml`). Em 1280x720, que é um notebook Full HD
  com escala de 150%, o fim de música perdia o nome e os botões, o QR passava da
  borda e os nomes do ranking viravam "E...".
- A tela não apaga com o app aberto (`main.keep_screen_on`).

**No celular**
- "Desistir" tira o próprio pedido da fila (`POST /api/withdraw`) e a TV avisa.
- "Você é a próxima pessoa a cantar" e "É a sua vez!" em qualquer aba, com
  vibração onde o celular permite. Só com a página aberta e a tela acesa: ela
  confere a cada 5 s.
- Mensagens próprias para sem Wi-Fi e para festa que já acabou.

**Não verificado:** microfone de verdade, dois microfones, celular de verdade
(vibração), Tailscale, preparo na GPU e instalação no notebook.

## Ajustes para a festa (22/12/2026)

Os quatro primeiros itens da avaliação (`karaoke-docs/AVALIACAO-2026-12-22.md`),
aplicados no mesmo dia. Para desfazer só eles:
`E:\karaoke\rollback\2026-12-22-antes-dos-ajustes\LEIA-ME.txt` (só neste
computador, fora do repositório).

**Ler de longe**
- A cor dos textos apagados (`textMuted` e `stateIdle` no `Theme.qml`, `--t3` no
  celular) passou de `#6B5B86` para `#9C8CBA`: contraste de 6,6 para 1 no fundo,
  antes 3,3. Vale para a próxima linha da letra, as dicas da fila e a música no
  ranking.

**Caixa de som**
- Quando o microfone ouve a caixa, a nota vale e leva um sinal (ícone `speaker`)
  no fim da música, no ranking da TV e no do celular. Antes ficava fora.
- `session.final` devolve `heard_speaker` e `speaker_reasons` no lugar de
  `rejected` e `reject_reasons`. O banco ganha a coluna
  `performances.heard_speaker` sozinho, ao abrir.
- As notas recusadas antes continuam fora. Um notebook ainda na versão anterior
  segue recusando, porque já disse isso na tela dele.
- Música, nível e sinal do ranking saem da mesma linha da melhor nota
  (`Library.ranking`). Empate: fica na frente quem fez a nota primeiro.

**Menos termo técnico**
- No menu, "Execução" virou "Cantar" e "Fim de música" virou "Resultado".
- "Atualizar biblioteca", "Preparar todas as músicas" e "Sílabas em todas" saíram
  da Biblioteca. Estão em Configurações > Músicas, no cartão "Cuidar da
  biblioteca", com o que cada um faz.
- Saíram o ponto âmbar ao lado da letra e a contagem de linhas confirmadas antes
  de cantar.
- O fim da música mostra quatro barras. "Dinâmica" continua valendo 8% da nota.

**Celular e fila**
- Em festa nova, o último nome usado naquele celular já vem escrito: basta tocar
  em "Entrar". O navegador guarda por endereço; se o IP da TV mudar, pede de novo.
- "Sem letra" em âmbar na fila da TV, na biblioteca e no celular. Antes tinha a
  cor de "pronta".

**Não verificado:** microfone e caixa de som de verdade, celular de verdade e
instalação no notebook.

## Ajustes do teste como participante (23/12/2026)

Seis ajustes que saíram de uma festa simulada, jogada do pedido no celular até o
ranking. Para desfazer só eles, no projeto e na cópia do atalho ao mesmo tempo:
`E:\karaoke\rollback\2026-12-23-antes-dos-ajustes-do-teste\LEIA-ME.txt` (só
neste computador, fora do repositório).

- **Nível inicial:** quem nunca escolheu um nível começa no Muito fácil
  (`FIRST_DIFFICULTY`, em `perform_bridge.py`), e não no Muito difícil, em que
  uma pessoa comum fica perto de 18. O nível já escolhido continua salvo, e nota
  antiga sem nível segue contando como Muito difícil.
- **Número durante a música:** é a nota até ali, pela mesma conta do fim. Seis
  cantorias de verdade foram repassadas pelo código, com o resto da música
  contado: a tela terminava de 23 a 51 pontos abaixo da nota, e agora termina a
  no máximo 2,1 dela. A nota do fim não mudou. Quem encerra no meio vê a nota sair
  abaixo do que a tela mostrava, porque o que faltou conta como não cantado.
- **Chamada para cantar:** foto e nome grandes, a música, o tom e um botão só.
  Contagem 3, 2, 1 antes do som, porque em 7 das 40 músicas a letra começa antes
  dos 2 s; `Espaço` ou `Esc` cancelam. A pontuação, as barras e o título de quem
  cantou antes não aparecem mais.
- **Aviso da caixa de som:** uma vez por música, por 6 s. Antes ficava em cima das
  barras quase a música inteira e pedia fone, quando a nota já vale com caixa.
- **Aviso "entrou na fila":** na tela da fila fica embaixo, ao lado do QR. Antes
  tapava dois dos três cantos que a câmera procura. Nome comprido encolhe em vez
  de passar da janela, e o clique fecha o cartão.
- **Linha da voz:** salto de 3 semitons ou mais só aparece se durar 40 ms, e aí a
  linha corta em vez de riscar a tela (`LEAP` e `HOLD` em `smooth.py`,
  `TRAIL_CUT` em `session.py`). Nas mesmas seis cantorias, os riscos verticais
  caíram de 82 a 181 por minuto para 0 a 11. O atraso da
  linha segue entre 30 e 40 ms.
- **Testes:** parte nova `chamada` e mais quatro verificações em `tela`. A janela
  escondida agora acha as fontes do Windows sozinha; sem isso, três medidas de
  tela falhavam sem nada estar errado.

**Não verificado:** esta versão com microfone, caixa de som e celular ligados. As
cantorias de verdade foram repassadas a partir das gravações.

## Feedback pelo celular e ordem das músicas (23/12/2026)

Dois pedidos do usuário, os itens G e H do roadmap (`karaoke-docs/PROJETO.md`,
8.2). Para desfazer só eles, no projeto e na cópia do atalho ao mesmo tempo:
`E:\karaoke\rollback\2026-12-23-antes-do-feedback-e-da-ordem\LEIA-ME.txt` (só
neste computador, fora do repositório).

**Feedback**
- **Escrever:** aba **Feedback** na página do QR, aberta a todos. A pessoa escolhe
  "Comentário" ou "Erro", escreve até 1000 letras e envia. O nome vem preenchido;
  quem não quer se identificar apaga, e ele continua apagado ao trocar de aba.
- **Ler:** "Ver feedbacks (quem organiza)" pede o PIN de quem organiza **toda
  vez**, mesmo com o Controle liberado naquele celular. Mostra as 200 mais novas,
  separadas em "Nesta festa" e "Festas anteriores", e some ao sair da aba. PIN
  errado conta para o bloqueio de 5 tentativas.
- Escrever não cria cantor nem mexe na fila ou no ranking. A TV não avisa que
  chegou mensagem.
- **Limite:** 5 mensagens por celular a cada 10 minutos, contra brincadeira. Para
  isso o endereço do celular fica só na memória do app; não vai com a mensagem.
- **Sem conexão com o desktop:** a mensagem espera em `data/pendentes.json`, como
  as notas, e entra com a hora e a festa em que foi escrita. A lista só abre com
  conexão e nunca fica guardada no notebook, onde abriria sem o PIN.
- **Servidor ainda na versão anterior:** a aba avisa que é preciso desligar e
  ligar o servidor, em vez de fingir que guardou. O resto do app segue igual.
- **No código:** tabela `feedback` (`db.py`; banco antigo a ganha ao abrir), rotas
  `POST /api/feedback` `{s, id, kind, text, name}` e `POST /api/feedback/list`
  `{s, pin}` (`_Remote.feedbacks`). No modo servidor, `save_feedback` e
  `feedbacks` pelo `/api/rpc`. O `id` vem do celular: a mesma mensagem reenviada
  depois de uma falha não entra duas vezes.

**Ordem das músicas**
- "Ordenar por" Artista, Título ou Recentes, ao lado da busca da Biblioteca.
  "Recentes" são as que entraram há menos tempo. A escolha fica salva
  (`library_ui.order`), e as setas do celular chegam nos três botões.
- A mesma escolha na aba **Músicas**, lembrada em cada celular. A lista de lá tem
  no máximo 60 músicas, e agora o corte vem depois da ordem.
- Acento e diferença entre maiúscula e minúscula não contam mais (`sort_songs`, em
  `library.py`). Antes, nome começado por letra minúscula ou com acento ia para
  depois do Z. Na biblioteca de 23/12/2026, 3 das 49 músicas estavam fora do lugar.
  Música sem artista continua no começo.

**Testes:** partes novas `feedback` e `ordem`, 15 verificações. A janela de teste
agora abre só com a música de amostra (`preparado/`). Com a biblioteca deste
computador, uma verificação antiga falhava sem nada estar errado.

**Não verificado:** celular de verdade. A página foi usada num navegador do
computador, em larguras de 320 a 412 px.

## Correções da festa simulada (23/12/2026)

Dez correções que saíram de uma festa de mentira jogada por oito agentes, com TV,
celulares, sons e vozes simulados. Para desfazer só elas, no projeto e na cópia do
atalho ao mesmo tempo:
`E:\karaoke\rollback\2026-12-23-antes-das-dez-correcoes\LEIA-ME.txt` (só neste
computador, fora do repositório).

**Fila e vez** (`app_bridge.py`, `library.py`, `server_client.py`)
- **Pedido que não abre sai da frente.** Na primeira falha fica atrás de quem ainda
  não tentou; na segunda vai para o fim da fila. Antes, dois pedidos com defeito se
  revezavam na frente e a terceira pessoa nunca era chamada. A tela do erro ganhou
  "Chamar a próxima pessoa".
- **Pergunta antes de cortar.** Chamar outra pessoa com música tocando ou em pausa
  abre "Parar a música de Ana?". Pelo Controle, a pergunta aparece no celular de quem
  tocou, e não em cima da letra. Página aberta antes desta versão não sabe perguntar:
  aí quem pergunta é a TV.
- **O segundo toque não pula gente** (`SECOND_TOUCH_S`): não vale enquanto a música
  abre, nem nos 2,5 s depois que o nome aparece.
- **Quem foi chamado e ainda não começou** volta para a fila, logo em seguida, quando
  outra pessoa entra no lugar. Antes ia para "já cantou".
- **Passar a vez**, no cartão PRÓXIMO, para quem saiu da sala: quem vem depois passa na
  frente, e a pessoa fica logo atrás.
- **O app fechou no meio da música:** ao abrir, o pedido de quem cantava volta para a
  frente da fila. Cada computador só mexe no pedido que ele mesmo chamou (`on_stage`,
  no `settings.json`).
- "Cantar agora" abre com o nome anterior selecionado: digitar troca o nome, em vez de
  juntar os dois.

**Letra** (`enter_times`, em `perform_bridge.py`)
- A linha só sai depois de cantada inteira. Medido nas 51 músicas deste computador: as
  palavras cantadas com a linha já fora da tela caíram de 2.107 para 774, de 19.384. As
  que sobram são de linhas que se atropelam no tempo.
- No "prepare-se", a primeira linha já aparece, junto da barra do quanto falta.

**Celular e PIN** (`web/index.html`, `guest_server.py`, `pin.py`)
- Toque duplo em **Pedir** faz um pedido só: o botão vira "Na fila" por 2,5 s, e a TV
  ignora o mesmo pedido repetido em 4 s (`SAME_ORDER_S`).
- Em **Baixar**, o motivo de uma falha quebra em linhas. Antes a página ficava mais
  larga que o celular e o menu de baixo saía da tela.
- Tocar em **Liberar** com o PIN vazio não conta como erro, e as 5 tentativas são por
  celular. Antes, um celular errando trancava o PIN da festa inteira.
- **Dupla com um microfone só na TV:** a página avisa antes do pedido, e "Cantar agora"
  pelo Controle diz o que falta, sem tirar a TV do lugar.

**Dupla com um microfone mudo** (`duet_scores`, em `session.py`)
- A TV avisa 5 s depois da primeira nota: "Não ouço o microfone de Bia. Veja se está
  ligado." No fim, a nota sai para quem foi ouvido; a outra pessoa fica "sem nota" e não
  entra no ranking. Antes a dupla inteira acabava em "Algo deu errado".

**O som parou** (`player.py`, `devices.py`, `PerformScreen.qml`)
- Cabo solto, TV desligada, microfone sem bateria: a música pausa em cerca de 2 s e a TV
  diz o que conferir. **Continuar** abre o som de novo e segue do mesmo ponto, com a nota
  até ali valendo, mesmo que o som volte por outro aparelho (a tela diz qual). Antes a
  tela congelava em "tocando", sem explicar nada.
- Se só o microfone 2 da dupla sumir, a música continua e a TV avisa.
- A placa dá sinal a cada 10 ms, até com a música em pausa. Sem sinal por 1,5 s
  (`SOUND_GONE_S`), confirmado 0,25 s depois, o som parou. Um engasgo curto do
  computador não pausa a música.
- Na festa simulada, com duas quedas na mesma música, a nota foi 94,8 e 94,9. Sem queda,
  94,9.

**Erros em português** (`plain.py`, novo)
- Som que não abre, música com arquivo ruim, busca ou servidor fora do ar, download que
  falhou e app aberto duas vezes: a tela diz o que houve e o que fazer. Quando há um
  código, ele fica no fim, entre parênteses, para quem for investigar. O Controle do
  celular mostra o mesmo motivo.

**Servidor:** as chamadas são as mesmas de antes. Esta versão funciona com o servidor
que ainda não foi religado.

**Testes:** partes novas `vez`, `linhas`, `celular`, `mudo` e `som`; ao todo, 72
verificações a mais. A parte `som` usa uma placa de mentira, com o tempo andado pelo
teste.

**Não verificado:** cabo puxado de verdade, microfones e caixa de som, vozes, iPhone e
Wi-Fi. Vale puxar o cabo do microfone no meio de uma música, uma vez, antes da festa.

**Ficou de fora:** duas decisões do usuário, em `karaoke-docs/PROJETO.md`, 8.2, item I.

## Ouvir a caixa de som (24/12/2026)

Para a festa em que o microfone de quem canta está ligado na caixa, e a caixa só tem
entrada: nada volta por cabo ao computador. O microfone do notebook ouve a caixa, o
programa desconta a música e a nota usa só a voz. Liga em Configurações > Áudio, painel
"Ouvir a caixa de som"; vem desligado e vale a partir da próxima música. Para desfazer, no
projeto e na cópia do atalho ao mesmo tempo:
`E:\karaoke\rollback\2026-12-24-antes-de-ouvir-a-caixa\LEIA-ME.txt` (só neste
computador, fora do repositório).

**Como funciona** (`engine/unmix.py`)
- **O que tocou vai junto.** Com `tap`, o `Player` põe na fila, ao lado de cada bloco do
  microfone, o que saiu para a caixa naquele instante, já com volume e guia vocal.
- **O atraso sai da própria música**, até 1,2 s (Bluetooth), e só vale visto duas vezes no
  mesmo lugar. A voz entra no tempo certo sem calibrar nada: o ajuste fino de latência não
  muda a nota neste modo.
- **Um filtro aprende como a caixa e a sala mudam a música** (0,25 s de eco) e ela é
  subtraída; o que sobra é abafado frequência por frequência.
- **Duas contas.** Durante a música, só com o que já passou, para a barra e a nota ao vivo.
  No fim, com a gravação inteira, em janelas de 12 s: é a nota que vale. Neste computador
  leva perto de 1 s por minuto de música, usando até 4 núcleos.
- **Retorno do microfone mudo:** o microfone aberto do lado da caixa daria microfonia.
- **Microfone sem tratamento** (`devices.untouched`): pede ao Windows o som sem cancelar eco
  e ruído, que apagaria a música. Aparelho que recusa abre do jeito comum.
- **Sem a música no microfone** (entrada errada, caixa desligada), vale o microfone cru, como
  sempre foi, com aviso na tela. Dupla também segue como sempre.
- Nada roda no callback de áudio. O filtro usa gradiente conjugado com FFT curta:
  `solve_toeplitz` dá o mesmo resultado, mas segura o Python por 17 ms de uma vez.

**Medido por simulação**, contra a mesma voz sozinha, nível Fácil, trechos de 60 s de seis
músicas, com cantor bom, cantor ruim e alguém calado:

| Situação | Antes: diferença média e pior | Agora: diferença média e pior | Calado antes | Calado agora |
|---|---|---|---|---|
| Caixa e notebook na mesma sala | 12,5 e 23,6 | 2,6 e 5,4 | 58 | 0 |
| Caixa no talo, distorcendo | 13,5 e 27,9 | 3,1 e 5,8 | 56 | 3 (até 19) |

O cantor bom ficou na frente do ruim nas seis, nas duas situações. Bluetooth, música
engasgando e volume mexido na caixa, em duas músicas: diferença média de 3 pontos e pior de
5. A espera da thread de áudio não mudou (pior caso 0,7 ms em 25 s; no modo comum, 0,6).

**Limites**
- Amigo cantando alto perto do notebook conta como voz. Com um amigo cantando junto, 12 dB
  abaixo do som da caixa, a nota mudou 5 pontos em média (pior caso 9), e quem ficou calado
  com o microfone na mão levou 50.
- A barra ao vivo só aparece 3 a 5 s depois de a música começar, e anda uns 70 ms atrás.

**Testes:** parte nova `sala`, 12 verificações, com uma sala de mentira.

**Não verificado:** caixa, sala, microfone de notebook e placa de verdade. Vale um ensaio
com uma música antes da festa.

## Pendências conhecidas

- A calibração de latência ainda é "driver + ajuste manual". Medição
  automática (bater palma no ritmo, por exemplo) fica para a Fase 5.
- A tela de teste não verifica se o Windows tem "aprimoramentos de áudio"
  (AGC, supressão de ruído) ligados no microfone. Se tiver, desligue no painel
  de som: eles distorcem dinâmica e contorno.
- Abertura medida em ~1,9 s, no limite da meta de 2 s.
- Latência real do A50 no WASAPI: 22 ms de entrada + 32 ms de saída = 54 ms,
  acima da meta de 50 ms. É compensada na tela e na nota; o ajuste fino da
  tela de teste corrige o que o driver informar errado.
- **Abertura:** 2,1 s com janela (meta 2 s). A página dos convidados e a
  varredura da biblioteca já sobem depois da janela.
- **Dependem do servidor com API** e não existem no modo local: busca por
  link colado, "melhorar qualidade" em lote,
  upload com retomada e andamento.
- **Firewall:** celulares só abrem a página se o Windows permitir conexões de
  entrada do Python na porta 8080.
- O preparo local mostra marcos por etapa, não porcentagem medida.
