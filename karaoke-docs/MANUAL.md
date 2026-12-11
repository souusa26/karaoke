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
| **Dinâmica** | Se você variou o volume como a gravação original |
| **Cobertura** | Quanto da música você cantou |

Cantar uma oitava acima ou abaixo **não tira ponto**. O programa percebe e
ajusta sozinho. Homem cantando música de mulher pontua normalmente.

Vibrato, por enquanto, **tira ponto na estabilidade**. É uma limitação
conhecida e está na lista para corrigir.

---

# PARTE 2 — Como vai funcionar quando estiver pronto

Nada desta parte existe ainda.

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

Regras:

- Cada pessoa pode ter no máximo 3 músicas pendentes
- Dá para entrar na fila com música ainda baixando. A prioridade do download
  segue a posição na fila
- Se chegar a vez e a música não estiver pronta, pula para o próximo e volta
  depois
- A tela do notebook manda: dá para reordenar e remover de lá

## Ranking

Por melhor nota, não por média, para não punir quem cantou de brincadeira
depois de cantar bem. Dá para ver geral e por música.

O tom preferido fica salvo por pessoa, com ajuste específico por música quando
você quiser.
