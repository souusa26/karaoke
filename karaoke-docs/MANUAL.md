# MANUAL.md

**Passo a passo de uso.**

> **Importante:** o programa está em construção. Hoje funciona a parte de
> preparar uma música e cantar pelo terminal, que serve para validar a
> pontuação. A interface gráfica, a fila da festa e o QR ainda não existem.
> A Parte 1 é o que você consegue fazer agora. A Parte 2 descreve como vai
> funcionar quando estiver pronto, e está aqui para você saber onde isso vai
> chegar.

---

# PARTE 1 — O que já dá para usar

## 1. O que você precisa

**No desktop** (o que tem a RTX 3060):

- Python 3.11 ou mais novo
- Uma música em arquivo, de preferência FLAC ou WAV. MP3 funciona, mas quanto
  melhor a fonte, mais limpo fica o instrumental

**No notebook** (ou no próprio desktop, para testar):

- Python 3.11 ou mais novo
- Fone de ouvido. Não use caixa de som: o microfone capta a própria música e a
  nota sai errada
- Um microfone

## 2. Instalar

Abra o terminal na pasta `karaoke-slice`.

**No desktop**, que vai preparar as músicas:

```bash
pip install numpy scipy sounddevice soundfile
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121
pip install demucs torchcrepe
```

A segunda linha baixa uns 2,5 GB. É normal.

**No notebook**, que só vai cantar:

```bash
pip install numpy scipy sounddevice soundfile
```

Só isso. O notebook não precisa de nada pesado.

## 3. Conferir que está tudo certo

```bash
python test_slice.py
```

Deve imprimir três tabelas e terminar com "pior erro: 0.4 cents". Se terminar
assim, está funcionando.

## 4. Preparar uma música

No desktop, com a música à mão:

```bash
python prepare.py "C:\Musicas\minha_musica.flac" --out ./preparado
```

O que acontece, em ordem:

1. O Demucs separa a música em voz e instrumental. Leva de 10 a 20 segundos na
   sua 3060
2. O CREPE analisa a voz isolada e extrai a melodia que você vai ter que cantar
3. Os arquivos ficam na pasta `preparado`

No fim ele imprime quantas notas encontrou e qual a extensão da melodia em
semitons. Se disser "0 notas", a música provavelmente é instrumental ou o vocal
é muito baixo na mistura.

**Dica:** se o instrumental sair com resquício de voz, repita com qualidade
melhor:

```bash
python prepare.py "musica.flac" --out ./preparado --model htdemucs_ft
```

Fica 4 vezes mais lento, entre 40 e 80 segundos, e o resultado é melhor.

## 5. Testar o microfone antes de cantar

Veja quais dispositivos o programa enxerga:

```bash
python sing.py --list-devices
```

Anote o número do seu microfone e do seu fone.

## 6. Cantar

```bash
python sing.py ./preparado
```

Se precisar escolher os dispositivos:

```bash
python sing.py ./preparado --in-device 1 --out-device 3
```

Enquanto a música toca, o terminal mostra em tempo real:

```
  12.3s  alvo   G4  voce   G4    +12c
```

- **alvo** é a nota da música naquele instante
- **voce** é a nota que você está cantando
- O número em cents é o quanto você está acima ou abaixo. Positivo é acima.
  Entre -25 e +25 está afinado

No fim aparece a pontuação:

```
TOTAL  78.4
  afinacao     82.1
  ritmo        74.0   (31 notas com ataque)
  estabilidade 88.3
  dinamica     61.0
  cobertura    95.0   (38/40 notas)
  oitava +0  offset +18 ms
```

A linha final diz se você cantou em outra oitava (não tira ponto) e qual o
desalinhamento de tempo que o programa detectou e descontou. Se esse offset
vier sempre alto, vale ajustar o `--latency-ms`.

E embaixo, as cinco notas em que você mais desafinou, com o instante de cada
uma, para você saber onde treinar.

## 7. Opções úteis

```bash
# Com guia vocal, para aprender a música
python sing.py ./preparado --guide 0.3

# Volume do instrumental
python sing.py ./preparado --volume 0.6

# Ajuste manual de latência, se o ritmo parecer deslocado
python sing.py ./preparado --latency-ms 45
```

## 8. Problemas comuns

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| "vazamento de caixa: 0.85" no fim | Você está usando caixa de som | Troque por fone |
| Nota de ritmo baixa mesmo cantando no tempo | Latência mal compensada | Ajuste com `--latency-ms` até o ritmo subir |
| "voce  -" o tempo todo | Microfone mudo ou muito baixo | Confira o dispositivo com `--list-devices` e o volume de entrada do Windows |
| Instrumental com voz de fundo | Fonte muito comprimida | Use arquivo de melhor qualidade, ou `--model htdemucs_ft` |
| "0 notas" ao preparar | Vocal muito baixo na mistura | Tente outra gravação da mesma música |
| Afinação boa mas nota total baixa | Você pulou trechos | Olhe a linha de cobertura |

## 9. Como ler a pontuação

| Dimensão | O que mede |
|---|---|
| **Afinação** | Se você acertou as notas. É a que mais pesa |
| **Ritmo** | Se você entrou na hora certa |
| **Estabilidade** | Se você segurou a nota firme ou oscilou |
| **Dinâmica** | Se você variou o volume como a gravação original. Vale 8% e o app não mostra essa barra |
| **Cobertura** | Quanto da música você cantou |

Cantar uma oitava acima ou abaixo **não tira ponto**. O programa percebe e
ajusta sozinho. Homem cantando música de mulher pontua normalmente.

Vibrato, por enquanto, **tira ponto na estabilidade**. É uma limitação
conhecida e está na lista para corrigir.

---

# PARTE 2 — Como vai funcionar quando estiver pronto

Escrita antes do app, como plano. Em 22/12/2026 quase tudo aqui já existe, e
algumas coisas ficaram diferentes. O roteiro atual do dia da festa está em
`preparacao-ambiente/Fora da rede/LEIA-ME.txt`.

## O desenho geral

O desktop fica ligado em casa, processando as músicas. O notebook vai para onde
a festa estiver e se conecta ao desktop pelo Tailscale. Quem canta usa o
notebook com fone. Os convidados usam o celular.

## Adicionar músicas

Três jeitos:

1. **Arrastar arquivos na janela do notebook.** Pode selecionar uma pasta
   inteira; ele sobe um por um e retoma se cair
2. **Jogar numa pasta do desktop.** Tudo que aparecer ali entra sozinho
3. **Buscar por nome** nas fontes conectadas (Jamendo, Internet Archive), e
   clicar para baixar

Em todos os casos a música aparece no catálogo em poucos segundos e vai ficando
pronta por etapas. Você vê a barra andando e já pode cantar antes de a letra
chegar.

## Botões de manutenção

No app, ficam em Configurações > Músicas.

- **Atualizar biblioteca:** varre a pasta vigiada, retoma o que falhou e avisa
  se algum arquivo sumiu
- **Melhorar qualidade:** reprocessa com o Demucs bom as músicas que foram
  preparadas no modo rápido. Roda em segundo plano

## Configurações

**Microfone:** dispositivo, modo exclusivo, buffer, ganho, medidor de nível, e
uma aferição de ruído de fundo que pede 3 segundos de silêncio e sugere o
limiar sozinho.

**Áudio:** dispositivo de saída, volume do instrumental, volume do guia vocal,
volume do monitoramento da própria voz, transposição de tom e andamento.

**Calibração de latência:** valor automático mais ajuste fino manual. Fica
salvo por dispositivo, então trocar de fone não zera o ajuste.

## Tela de teste

Mostra em tempo real o nível de entrada, a nota que você está cantando com
frequência e desvio em cents, a latência medida, e a estabilidade quando você
segura uma nota. Serve para conferir tudo antes de cantar, em vez de descobrir
no meio da música.

## Festa

Na tela do karaokê aparece um **QR Code** entre as músicas, com o endereço em
texto embaixo para quem não consegue escanear.

Quem escaneia abre uma página no celular e pode:

- Procurar música no catálogo e nas fontes conectadas
- Pôr música para baixar, vendo o progresso
- Digitar o nome e entrar na fila para cantar
- Escolher o tom que prefere naquela música
- Deixar um comentário ou avisar de um erro, com ou sem o nome (já existe)

Regras:

- Cada pessoa pode ter no máximo 3 músicas pendentes
- Dá para entrar na fila com música ainda baixando. A prioridade do download
  segue a posição na fila
- Se chegar a vez e a música não estiver pronta, pula para o próximo e volta
  depois
- A tela do notebook manda: dá para reordenar e remover de lá

## Imprevistos na festa

Já existe, desde 23/12/2026.

| O que aconteceu | O que fazer |
|---|---|
| Quem está em PRÓXIMO saiu da sala | **Passar a vez**, no cartão da pessoa em Fila e QR. Ela fica logo atrás de quem passou na frente |
| É preciso chamar outra pessoa no meio de uma música | Chame normalmente. O app pergunta antes de parar. Para guardar a nota de quem canta, use antes **Encerrar e ver nota** |
| A música não abriu | **Chamar a próxima pessoa**, na própria tela do erro. O pedido que falhou continua na fila |
| "O som parou" | Confira microfone, caixa de som e cabos, e toque em **Continuar**. A música segue do mesmo ponto, com a nota valendo |
| "Não ouço o microfone de..." | Ligue o microfone. Se ele ficar mudo até o fim, a nota sai só para quem foi ouvido |
| "O microfone de... desligou" | Ligue de novo, pause e continue |
| O app fechou no meio de uma música | Abra de novo. A pessoa volta para a frente da fila |
| Erraram o PIN cinco vezes no celular | Só aquele celular espera 1 minuto. Os outros e a TV seguem normais |

Dupla usa dois microfones. Com um só ligado na TV, o celular avisa antes do pedido:
escolha o Microfone 2 em Configurações > Microfone.

## Voz e música saindo na mesma caixa

Já existe, desde 24/12/2026. Serve quando o microfone de quem canta está ligado na caixa de
som, e não no computador. O microfone do próprio notebook ouve a caixa, o programa desconta
a música e dá a nota só pela voz.

1. Ligue o som do notebook e o microfone de quem canta na caixa
2. Em **Configurações > Microfone**, escolha como entrada o microfone do notebook e, como
   saída, a que vai para a caixa
3. Em **Configurações > Áudio**, painel **Ouvir a caixa de som**, clique em **Desligado**
   para ligar. Vale a partir da próxima música
4. Deixe o notebook perto da caixa, e longe de quem conversa ou canta junto
5. Ensaie com uma música. O mesmo painel conta como foi

| O que apareceu | O que fazer |
|---|---|
| "Não ouvi a caixa de som pelo microfone" | A entrada escolhida não é o microfone do notebook, ou a caixa está baixa demais. A nota saiu do jeito comum |
| "O som da caixa chega estourado ao notebook" | Afaste o notebook da caixa ou baixe o volume dela |
| A barra da voz demora a aparecer | Normal: ela aprende a música nos primeiros segundos. A nota do fim refaz a conta inteira |
| Quem ficou calado ganhou pontos | Alguém cantou perto do notebook. Afaste o notebook das pessoas |
| Música por Bluetooth, e a letra aparece antes do som | Durante a música, tecla `]`: cada toque atrasa a letra 50 ms (`[` adianta). Fica guardado para aquela música. A nota não depende disso |

Neste modo o **Retorno do microfone** fica mudo: a voz já sai na caixa.

## Ler os feedbacks

Já existe, desde 23/12/2026.

1. No celular, abra a página do QR e toque em **Feedback**
2. Toque em **Ver feedbacks (quem organiza)**
3. Digite o PIN de quem organiza, o mesmo da aba Controle

O PIN é pedido toda vez, e a lista some ao sair da aba. As mensagens das festas
anteriores continuam lá, separadas das de hoje.

Se aparecer que o servidor ainda está na versão anterior, desligue e ligue o
servidor no desktop.

## Ordem das músicas

Já existe, desde 23/12/2026. Na Biblioteca, **Ordenar por** fica ao lado da busca:
Artista, Título ou Recentes (as que entraram há menos tempo). No celular, a mesma
escolha está na aba **Músicas**. Cada um lembra a sua.

## Ranking

Por melhor nota, não por média, para não punir quem cantou de brincadeira
depois de cantar bem. Dá para ver geral e por música.

O tom preferido fica salvo por pessoa, com ajuste específico por música quando
você quiser.
