# Avaliação do karaokê (22/12/2026)

Feita depois das correções do mesmo dia, pensando no uso descrito: poucas vezes,
ambiente amigável, amigos próximos. O que tem número foi medido. As notas, de 0 a
10, e as sugestões são opinião.

**Depois desta avaliação:** os itens 1 a 4 da lista "O que fazer antes da próxima
festa" foram aplicados no mesmo dia. O texto e as notas abaixo são de antes deles.
O que mudou está no `karaoke-client/README.md`, em "Ajustes para a festa".

## Em resumo

Serve bem para a festa, depois de um ensaio: a versão corrigida ainda não rodou com
microfone e celular de verdade. O que os convidados veem (celular, letra, resultado,
pódio) é a parte mais forte. Três coisas ainda atrapalham:

1. a próxima linha da letra é difícil de ler de longe;
2. com caixa de som, uma cantoria boa pode ficar fora do ranking;
3. quem organiza ainda esbarra em termos e botões técnicos.

E o projeto já é maior do que o uso pede. Não falta recurso, falta simplificar.

## Notas

| Área | Nota | Por quê |
|---|---|---|
| Combina com festa de amigos | 8,5 | Fila por QR, dupla, foto e pódio. Falta a festa andar sozinha entre as músicas |
| Beleza e identidade | 8,5 | Visual próprio, igual na TV e no celular |
| Leitura de longe | 6 | Próxima linha com contraste de 2,4 para 1; o mínimo recomendado para letra grande é 3 |
| Tamanhos de tela | 9 | Corrigido hoje, conferido de 1100x720 a 1920x1080 |
| Convidado no celular | 9 | Três passos: ler o QR, pôr o nome, pedir. Nada para instalar |
| Quem organiza | 6,5 | Quatro passos até cantar, com termos técnicos no caminho |
| Diversão | 8 | Nota com rufar e confete, frases, recorde, dupla |
| Nota justa | 7 | Ritmo corrigido e ranking por nível; pesos ainda não calibrados |
| Letra | 7,5 | As 39 músicas têm letra; em 6 faltam 20 s ou mais |
| Som e microfone | 6 | Pensado para fone; com caixa, 2 de 24 cantorias ficaram fora do ranking |
| Aguentar a festa | 8,5 | Queda de internet não para música já baixada nem perde nota |
| Velocidade | 9 | Abre em 2,1 s; a música carrega em 1,4 a 2,3 s |
| Segurança e privacidade | 8,5 | A voz não é gravada; nomes e fotos ficam no seu computador |
| Acessibilidade | 5,5 | Não depende só de cor, mas o contraste é baixo e não há leitor de tela |
| Instalar e levar | 6 | Pede o desktop ligado em casa ou uma instalação de 20 a 40 minutos |
| Código e testes | 7,5 | 313 verificações em 30 s; muita coisa sem commit |
| Documentação | 6 | 31 mil palavras e nenhum manual atual de uso |
| Tamanho para o uso | 5 | 23 mil linhas para poucas festas |

## Visual

**Bom.** Identidade forte e coerente: neon sobre fundo escuro, ícones desenhados,
capas grandes, pódio, confete. A linha que está sendo cantada tem 56 px e lê bem.
O resultado é o ponto alto da festa.

**Atrapalha.**

- O roxo apagado dos textos secundários tem contraste de 3,3 para 1 no fundo e de
  2,4 para 1 sobre a capa da música. O recomendado é 4,5 para texto comum e 3 para
  letra grande. Ele aparece em 96 lugares: próxima linha da letra, dicas da fila,
  nome da música no ranking.
- "Sem letra" aparece na fila com a mesma cor de "pronta". Deveria ser um alerta.
- Um ponto âmbar marca a linha cuja sincronia não foi confirmada. São 24% das
  linhas na música mediana, e ninguém na festa sabe o que ele quer dizer.

**Sugestão.** Trocar uma cor só, em `Theme.qml`, resolve os 96 lugares: `#9C8CBA`
dá 6,6 no fundo e 4,7 sobre a capa.

![Próxima linha da letra, hoje e com a cor sugerida](imagens/avaliacao-proxima-linha.jpg)

**Telas menores (corrigido hoje).** Num notebook Full HD com escala de 150%, ou
numa TV 4K com escala de 300%, sobram 1280x720 pontos de tela, e quatro telas cortavam.

![Fim de música e fila em 1280x720, antes e agora](imagens/avaliacao-tela-pequena.jpg)

## Facilidade de uso

**Convidado.** Lê o QR, põe o nome e pede. O celular avisa quando a vez chega e
explica quando está fora do Wi-Fi. Um incômodo: o nome é pedido de novo a cada
festa. Bastaria sugerir o último.

**Quem organiza.** Abrir, escolher a música, dizer quem canta e começar. Entre uma
música e outra são dois cliques: "Próximo da fila" e "Começar". O que confunde quem
usa duas vezes por ano:

- "Execução" e "Fim de música" no menu. "Cantar" e "Resultado" dizem mais.
- "Atualizar biblioteca", "Preparar todas as músicas" e "Sílabas em todas" no alto
  da tela principal. São manutenção: cabem em Configurações > Músicas.
- O aviso antes de cantar manda pôr fone, mostra "39 de 52 linhas com sincronia
  confirmada" e oferece "Outra pasta...".
- O teste de microfone fala em API de áudio, dB e latência. Para a festa bastaria
  "fale alguma coisa" e um sinal de que está tudo certo.

## Diversão

Tem o que faz a sala reagir: rufar, frase conforme a nota, recorde pessoal, lugar no
ranking, foto de quem entrou na fila. O que mais faria diferença é a festa andar
sozinha: depois do resultado, chamar a próxima pessoa com uma contagem que dá para
cancelar.

## Nota e letra

- **Ritmo:** estava errado e foi corrigido. A voz original contra ela mesma tirava
  54 de ritmo; agora tira 97.
- **Níveis:** o Muito fácil é o que combina com a festa. Nas 10 músicas cantadas
  nele a nota ficou entre 67 e 88, com mediana de 80.
- **Dinâmica:** ficou entre 0 e 38 nas 24 músicas cantadas de verdade. No resultado
  isso é barra vermelha para todo mundo, sempre. Vale só 8% da nota: eu tiraria da
  tela.
- **Letra:** cobre 97% da voz na música mediana. Conferir antes da festa as que têm
  mais voz sem letra: Numa Ilha (66 s), God Is (51 s), Obsessed (36 s), Lua Cheia
  (26 s), Já Sei Namorar (26 s) e 333 (22 s). Parte pode ser voz de fundo.
- "One Kiss" está duas vezes na biblioteca.

## Som e microfone

O app foi pensado para fone de ouvido, e festa costuma ter caixa de som. Com caixa,
o microfone ouve a música, e o app tira a nota do ranking quando isso passa do
limite. Aconteceu em 2 das 24 músicas cantadas de verdade. Uma delas tinha 99% da
letra cantada e nota 87.

**Sugestão.** Entre amigos, eu manteria a nota no ranking com uma marca, em vez de
tirar. É uma decisão de quem organiza.

## Aguentar a festa

Testado com o servidor desligado no meio: a música já baixada toca, a fila anda, o
resultado abre e a nota sobe quando a conexão volta. O banco ganha uma cópia por dia
de uso. A tela não apaga.

## Segurança e privacidade

Na medida certa para uso doméstico. A página dos convidados só abre com o código da
festa. Apagar música e controlar a TV pedem PIN. Da voz ficam só a altura e o volume,
nunca o áudio.

- O arquivo de cookies do YouTube, na pasta `API`, vale como uma senha: não envie
  essa pasta para ninguém. Ela não entra nos pacotes de instalação.
- Cinco PINs errados bloqueavam todo mundo por 60 s. Desde 23/12/2026, só o celular que
  errou.

## Instalar, levar e manter

- **Festa fora de casa:** clicar em "Preparar todas as músicas" antes de sair (cerca
  de 430 MB) tira a festa da dependência da internet. É o melhor caminho hoje.
- **Notebook:** continua com a versão antiga até ser atualizado. Testado: notebook
  antigo com desktop novo funciona, mas sem as correções de queda de internet.
- **Código:** 23 mil linhas, das quais 2,7 mil são testes. Desde 11/12/2026 não há
  commit: mais de 60 arquivos mudados ainda não estão no Git.
- **Manual:** o `MANUAL.md` ainda ensina pelo terminal. O roteiro do dia da festa
  está em `preparacao-ambiente/Fora da rede/LEIA-ME.txt`.

## O que fazer antes da próxima festa

| Ordem | Mudança | Tamanho | Situação |
|---|---|---|---|
| 1 | Cor mais clara na próxima linha e nos textos apagados | Uma linha | Feito em 22/12/2026 |
| 2 | Caixa de som: marcar a nota em vez de tirar do ranking | Pequeno | Feito em 22/12/2026 |
| 3 | Tirar da festa o que é técnico: nomes do menu, botões de manutenção, ponto âmbar, "Dinâmica" | Pequeno | Feito em 22/12/2026 |
| 4 | Celular lembra o último nome; "sem letra" em cor de alerta | Pequeno | Feito em 22/12/2026 |
| 5 | Chamar a próxima pessoa sozinho, com contagem para cancelar | Médio | Em aberto |
| 6 | Checagem rápida do microfone, em uma tela | Médio | Em aberto |

E um ensaio com o equipamento da festa: uma música com o microfone e a caixa de
verdade, na TV, com um celular na fila.

## O que eu não faria

- Várias festas ao mesmo tempo e ambiente de homologação (itens F e E do
  `PROJETO.md`). São os maiores do plano e não mudam nada numa festa de amigos.
- Calibrar mais a nota. No Muito fácil ela já cai numa faixa que agrada.

## O que não foi testado

Microfone de verdade, dois microfones, celular de verdade (a página foi usada num
navegador em tamanho de celular), Tailscale, YouTube, preparo na placa de vídeo e
instalação no notebook.

## Como foi medido

- Telas: capturas do app com dados de teste, em 1100x720, 1280x720, 1440x900 e
  1920x1080.
- Contraste: fórmula da WCAG 2, com as cores do tema e a cor atrás da letra, medida
  em uma música.
- Uso real: cópia do banco de 22/12/2026, só leitura. São 91 tentativas entre
  10/12 e 14/12, das quais 24 com metade ou mais da música cantada.
- Letra: os 39 pacotes em `pacotes/`.
- Velocidade: três músicas reais neste desktop, duas vezes cada.
