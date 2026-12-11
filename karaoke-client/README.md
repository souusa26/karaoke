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
| Fim de música | Abre sozinha ao acabar. Total conta em 600 ms (OutBack), cinco barras escalonadas em 80 ms, comparação com o melhor da pessoa na música, posição no ranking da festa, botões cantar de novo / próximo da fila / ver detalhe (cinco notas mais desafinadas, com instante, seta e cents). Vazamento de caixa: aviso sem acusação e fora do ranking. Demonstração não grava. |
| Biblioteca | Pacotes de `E:\karaoke\preparado` e `E:\karaoke\pacotes\*`. Busca sem acento por título ou artista. Cartão com selo de estado, duração e extensão vocal medida. Cantar agora ou pôr na fila. Áudios em `E:\karaoke\musicas` ainda não preparados aparecem com "Preparar", que roda o `prepare.py` com o `.venv-server` (só nesta máquina, uma música por vez). Arrastar arquivos na janela copia para `musicas\` e prepara. |
| Fila e QR | Próximo em destaque, fila com arrastar para reordenar e deslizar para remover. QR de 380 px com margem branca, endereço e código da festa em texto. "Começar festa nova" troca o código e zera fila e ranking da festa. |
| Página dos convidados | `http://IP:8080/?s=CODIGO`. HTML puro, 8,8 KB, sem nada externo. Entrar (sugere perfis parecidos: "joao" acha "João"), buscar e pedir, minha fila (quantas pessoas antes, atualiza a cada 5 s). No máximo 3 pendentes por pessoa. Código errado: 403. |
| Configurações | Microfone (mesmos dispositivos, gate e latência da tela de teste, salvos por dispositivo), Áudio (volume do instrumental e do guia vocal), Rede (estado da página dos convidados, IP local, Tailscale, código; endereço do servidor guardado para quando houver API), Sobre. |
| Ranking | Geral e por música, recorte "esta festa" ou "sempre". Pódio com o número da posição (não só cor) e lista. Melhor nota, recusadas fora. |

Extensão vocal no cartão: semitons do percentil 2 ao 98 das notas, um fato
medido. As faixas "fácil / média / difícil" (até 12, até 18, acima) são
escolha minha, não calibradas.

## Testes

```powershell
E:\karaoke\.venv-client\Scripts\python.exe E:\karaoke\karaoke-client\test_client.py
```

73 verificações. Motor de captura a 44,1 e 48 kHz: altura, histórico, aferição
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
- **Duas notas:** a do rodapé é estimativa ao vivo por nota (combo, brilho).
  A do fim é `score_performance`, a mesma do servidor, e é a que vai para
  `performance_*.json` no pacote, com `bleed` e `rejected`.
- **Dispositivos:** os escolhidos na tela de teste de microfone. No WASAPI,
  microfone e fone precisam da mesma taxa; o app avisa se não tiverem. O
  instrumental é reamostrado para a taxa do dispositivo no carregamento.
- A tela completa de resultado é a Fase 4; por ora a execução mostra uma
  versão enxuta (nota, cinco dimensões, aviso de caixa de som).

## Letra

`lyrics.json` do pacote, uma linha ativa (grande, acende palavra por palavra)
e a próxima (apagada). A linha acende 0,6 s antes da primeira palavra, para
dar tempo de ler. Linha que a verificação não confirmou leva um ponto âmbar.
Na tela de "pronto" aparece quantas linhas têm sincronia confirmada.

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
na tela final.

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

Limite 0,15. A nota final recusa se o volume **ou** a nota acusarem
(`reject_reasons` diz qual). Durante a música, `BleedWatch` faz a mesma conta
com contadores e, depois de 3 s de "voz" em trecho sem canto, mostra o aviso
"O microfone está ouvindo a música. Use fone de ouvido." Na repetição da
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
  erros bloqueiam por 60 s. A pasta vai para `E:\karaoke\lixeira` e pode ser
  recuperada; as notas já cantadas continuam no histórico.
- **Modo servidor:** o desktop roda `karaoke-server/api.py` (ver README do
  servidor) e o notebook roda este cliente com `--server 100.x.y.z:8765`. A
  biblioteca, a fila, o ranking, o preparo, as capas e a busca ficam no
  desktop; o notebook baixa cada música uma vez para `data/cache` (WAV viaja
  como FLAC, 31,9 MB em vez de 56,4 MB) e canta localmente, com a nota
  calculada no notebook. A próxima da fila é baixada antes da vez.
- **Instalação no notebook:** `karaoke-setup/gerar-pacote-notebook.py` gera
  `dist/karaoke-notebook.zip`; no notebook, extrair e rodar
  `instalar-notebook.ps1 -Servidor 100.x.y.z`.

## Foto dos convidados, prévia e lista na biblioteca (10/12/2026)

- **Foto (opcional):** na página dos convidados, ao entrar com o nome ou em
  "Minha fila", a pessoa pode tirar uma foto. O celular reduz para 320x320 em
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

## Letra completa (11/12/2026)

Ver `karaoke-slice/README.md`, seção "Letra completa". No cliente:
- Linhas que começam a menos de 0,6 s uma da outra (voz e coro quase juntos)
  aparecem juntas numa linha só, para nenhuma sumir da tela.
- O cartão da biblioteca avisa "letra: N s de voz sem letra" (acima de 8 s) ou
  "letra não conferida" (feita antes desta versão).
- Link "Letra" no cartão: mostra a cobertura, os trechos sem letra e as linhas
  transcritas; "Refazer automático" ou colar a letra e "Salvar e sincronizar".
  Funciona também no notebook (o servidor refaz a letra).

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
  upload com retomada, transposição e andamento.
- **Monitoramento da voz no fone** não existe no app; use o do headset.
- **Firewall:** celulares só abrem a página se o Windows permitir conexões de
  entrada do Python na porta 8080.
- O preparo local mostra marcos por etapa, não porcentagem medida.
