# Fatia vertical do scoring

Valida a única parte do projeto de karaokê que pode simplesmente não funcionar:
o sistema de avaliação. Sem servidor, sem banco, sem interface.

Se a nota que sai daqui fizer sentido quando você canta certo e quando canta
errado de propósito, o resto é construção.

## Arquivos

| arquivo | papel |
|---|---|
| `../shared/scoring.py` | Algoritmo de avaliação. Puro, sem áudio. É o mesmo código que o servidor vai usar para calcular a nota oficial. Movido para `shared/` em 10/12/2026. |
| `../shared/yin.py` | Detecção de altura em tempo real para o cliente. Sem torch. Movido para `shared/`. |
| `prepare.py` | Roda Demucs e CREPE sobre uma música e, no fim, a letra. Uma vez por música, no servidor. |
| `lyrics.py` | Letra sincronizada por palavra, com verificação da sincronia. Ver abaixo. |
| `sing.py` | Toca o instrumental, captura o microfone, pontua. |
| `test_slice.py` | Valida tudo com dados sintéticos, sem microfone e sem GPU. |

## Instalação

O servidor e o cliente têm dependências diferentes de propósito. Esta separação
é o que mantém o executável do cliente pequeno.

```bash
# Cliente: leve, sem ML
pip install numpy scipy sounddevice soundfile

# Servidor: pesado, só para preparar músicas
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121
pip install demucs torchcrepe
```

## Uso

```bash
# Valida o algoritmo sem precisar de nada
python test_slice.py

# Prepara uma música (precisa da GPU)
python prepare.py musica.flac --out ./preparado

# Canta
python sing.py ./preparado
python sing.py ./preparado --guide 0.25      # com guia vocal
python sing.py --list-devices
```

Use fone de ouvido. Com caixa de som, o microfone capta o próprio instrumental
e o detector mede a música em vez da sua voz. O `sing.py` avisa quando detecta
isso.

## Decisões que valem saber

**Afinação e cobertura entram como multiplicadores, não como parcelas da soma.**
Medido no `test_slice`: numa soma ponderada pura, cantar alturas aleatórias no
ritmo certo tirava 47 pontos, e cantar três notas perfeitas calando o resto da
música tirava 83. Como multiplicador, caem para 23 e 39.

**Oitava é corrigida uma vez para a performance inteira, não por nota.** Homem
cantando música de mulher está certo. Corrigir por nota deixaria alguém pular de
oitava à vontade sem perder ponto.

**O offset de tempo é estimado por correlação cruzada e descontado.** Quem está
150 ms atrasado na música inteira sofreu latência de sistema, não errou o ritmo.
Erro de ritmo irregular continua sendo punido.

**Dinâmica é normalizada pelo percentil 90 de cada um.** Torna a medida
invariante a ganho, o que importa em festa, onde cada pessoa canta num volume e
não dá para ajustar entrada a cada troca.

**Anti-fraude olha só os trechos sem vocal.** Correlacionar microfone e playback
na música inteira não separa nada: quem canta de verdade também canta onde o
vocal original canta, e a correlação dá 1.00 para todo mundo. Nos trechos de
introdução e solo, quem canta está calado e o microfone apontado para a caixa
não está.

**O YIN ganhou refinamento espectral.** A resolução do YIN é limitada pelo passo
inteiro de tau: a 988 Hz um tau já vale 38 cents. Refinar sobre o 4º harmônico
do espectro derrubou o pior erro de 15,3 para 0,4 cents. Custo medido: 0,29 ms
por quadro, contra orçamento de 10 ms.

## Resultado da validação

```
perfeita                     99.6 | af 100.0 rit  98.0 est 100.0 din 100.0 cob 100.0
oitava abaixo                99.6 | af 100.0 rit  98.0 est 100.0 din 100.0 cob 100.0
25 cents de desvio           86.9 | af  84.1 ...
50 cents de desvio           60.5 | af  49.9 ...
meio tom acima               24.0 | af   6.2 ...
tremido forte                79.1 | ...  est   8.2 ...
atraso fixo 150ms            99.5 | ... off +150ms  (detectado e descontado)
ritmo erratico               81.0 | ... rit  54.3 ...
pula 70% das notas           39.2 | ... cob  31.2
alturas aleatorias           22.6 | af   5.2 ...
```

## O que ainda precisa de você

**Calibração.** Os pesos e tolerâncias em `ScoringConfig` estão em valores
plausíveis, não calibrados. Nenhuma fórmula substitui gravar você e outras
pessoas cantando, ouvir, comparar com a nota e ajustar. Os dois botões
principais são `pitch_sigma_cents` (quão severo é o desvio) e
`display_gamma` (onde fica a média de um amador decente).

**Vibrato.** A dimensão de estabilidade hoje pune dispersão dentro da nota, e
vibrato é dispersão. Vibrato controlado entre 4 e 8 Hz deveria ser premiado, não
punido. O conserto é detectar a modulação periódica e excluí-la da medida.

**Latência.** O `sing.py` usa o que o driver reporta. Isso serve para o teste,
mas no app final precisa da rotina de calibração com ajuste fino manual, salva
por dispositivo.

**Guarde o contorno bruto.** O `sing.py` grava o detalhe por nota em JSON. No
servidor, guarde também o contorno de F0 completo. É o que permite recalcular o
histórico inteiro quando você mexer nos pesos, em vez de perder as notas antigas.
O `SCORING_VERSION` existe para isso.


## Letra sincronizada (`lyrics.py`)

```powershell
E:\karaoke\.venv-server\Scripts\python.exe lyrics.py ..\preparado
E:\karaoke\.venv-server\Scripts\python.exe lyrics.py ..\preparado --artist "João Gomes" --title "Dengo (Ao Vivo)"
E:\karaoke\.venv-server\Scripts\python.exe lyrics.py ..\preparado --text letra.txt
```

O `prepare.py` já chama no fim (`--no-lyrics` desliga). Falha aqui não
invalida o pacote, que continua cantável sem letra.

1. **Texto:** LRCLIB. Do nome do arquivo sai a busca; ganha a entrada cujo
   **título** está no nome do arquivo, depois versão ao vivo, letra
   sincronizada e duração mais próxima. Na primeira música, sem a exigência do
   título, ganhou outra faixa do mesmo DVD ("Pode Ficar"); a verificação
   acusou 0 de 46 linhas.
2. **Tempo:** alinhamento forçado com o MMS_FA do torchaudio (modelo de
   1,18 GB em `~/.cache/torch/hub`, baixado uma vez). Com letra sincronizada,
   cada linha é alinhada numa janela em torno do tempo do LRCLIB. O
   alinhamento da música inteira de uma vez escorregava até 9 s no fim.
3. **Verificação, três juízes por linha:** tempo do LRCLIB (marcado por
   gente), entrada da voz na referência do CREPE e confiança do alinhador.
   Linha reprovada vai como `ok: false` com o motivo, e o cliente mostra um
   ponto âmbar ao lado dela.

Primeira música (Dengo, ao vivo): 39 de 52 linhas confirmadas. Contra a
entrada da voz na referência, o alinhado erra 63 ms em mediana e o LRCLIB
361 ms. As 13 reprovadas são, na maioria, gritos de palco ("Vai!", "Oi!"),
trechos de plateia entre parênteses e linhas longe de qualquer entrada de voz.

A confiança do alinhador sozinha não reprova linha: o modelo é treinado em
fala, e em canto a mediana medida foi 0,17. Só abaixo de 0,05 conta.

## Letra completa (11/12/2026, `LYRICS_VERSION = 2`)

Pedido: toda música com a letra inteira, do início ao fim.

**Medido antes de mexer:** nenhuma linha se perdia no nosso processo. Cada
pacote tinha exatamente as linhas do LRCLIB. As faltas vinham de três lugares:

1. **O LRCLIB não tem tudo:** abertura, repetição e final às vezes não estão lá.
2. **Linhas sobrepostas:** as janelas por linha se sobrepõem, e o alinhador
   punha duas linhas no mesmo lugar (Xamego: "Ai que xamêgo bom" duas vezes em
   52,47 s; "Às vezes não" ficava 0,1 s na tela). Na tela, a linha sumia.
3. **Linha longe do tempo do LRCLIB:** God Is, primeira linha em 10,5 s em vez
   de 3,2 s.

**O que o `lyrics.py` faz agora, nesta ordem:**

- Linha que o alinhador põe a mais de 1 s do tempo do LRCLIB tenta de novo numa
  janela justa; se ainda escapar, vale o tempo do LRCLIB.
- Linha que começa junto ou antes da anterior vai para o tempo do LRCLIB.
- Lacunas: trechos de 1,5 s ou mais com voz na referência e nenhuma linha na
  tela. A linha conta como na tela até 4 s depois da última palavra, sem passar
  da seguinte (nota esticada não é letra faltando).
- As lacunas são transcritas pelo Whisper (faster-whisper, large-v3-turbo, na
  GPU, menos de 1 s por trecho) na trilha da voz. Sem letra no LRCLIB, a música
  inteira é transcrita.
- Dois juízes antes de aceitar uma linha transcrita: confiança do Whisper de
  0,5 ou mais, e o alinhador MMS reconhecer o texto no áudio (0,15 ou mais).
  Medido em God Is: as frases que o Whisper inventa ("Thank you", "They're
  happy") ficam entre 0,00 e 0,06; linhas certas, mediana 0,49. Também barra
  frases conhecidas de legenda ("see you next time", "obrigado por assistir").
- Linhas aceitas entram com `origin: "transcrita"` e aparecem com o ponto
  âmbar de "confira".
- `check.completeness` grava a cobertura antes e depois, o que foi aceito e
  recusado, e os trechos de voz que continuam sem letra.
- Se a transcrição falhar (sem GPU, sem modelo), a letra da fonte é salva assim mesmo.

**Resultado nas quatro músicas (voz com letra na tela):** Dengo 98%,
Xamego 90%, Burning Bridges 88%, God Is 74%. O que sobra são aberturas e finais
em que nem o LRCLIB nem o Whisper acharam palavra confirmável: pode ser
vocalize, coro, plateia ou instrumento vazando na trilha da voz. **Não
verificado de ouvido.** Ficam sinalizados no app (Biblioteca > "Letra"), onde
dá para colar a letra certa e o app sincroniza sozinho.

Garantia de 100% automática não existe: nenhuma fonte de letra é completa e a
transcrição de canto erra. O que o app garante é que nenhum trecho cantado fica
sem letra sem aparecer como aviso.

