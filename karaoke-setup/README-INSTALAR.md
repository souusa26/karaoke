# Instalação

## Layout esperado

```
E:\karaoke\
  karaoke-setup\       <- estes arquivos
  karaoke-slice\
  karaoke-server\
  karaoke-docs\
```

Os scripts descobrem a raiz do projeto a partir da própria localização, então
não precisam ser movidos. Aceitam tanto `karaoke-slice` quanto `slice` como
nome das pastas.

Os ambientes virtuais são criados na raiz, em `E:\karaoke\.venv-server` e
`E:\karaoke\.venv-client`.

---

## Passo 0: ffmpeg

Dependência real, não opcional. O `ingest/normalize.py` usa `ffprobe` para
validar e `ffmpeg` para converter tudo ao formato canônico. O Demucs também o
usa para ler formatos comprimidos.

```
winget install Gyan.FFmpeg
```

**Feche e reabra o terminal** depois, para o PATH atualizar.

---

## Passo 1: instalar

### No desktop (o que tem a RTX 3060)

```
E:\karaoke\karaoke-setup\install-server.bat
```

Ou dois cliques no arquivo.

Se a instalação do PyTorch falhar, passe outra variante de CUDA:

```
install-server.bat cu128
```

Para uma RTX 3060 qualquer variante de CUDA 11.8 em diante serve. Quais existem
hoje você confere em https://pytorch.org/get-started/locally/

O download do PyTorch é grande, uns 2,5 GB.

**Este ambiente também inclui o `sounddevice`**, então dá para preparar e cantar
na mesma máquina. Enquanto o cliente nativo não existe, é o jeito mais simples
de testar o ciclo completo.

### No notebook

```
E:\karaoke\karaoke-setup\install-client.bat
```

Rápido. Não leva torch, nem Demucs, nem CREPE.

Só vale a pena fazer isso agora se você quiser cantar no notebook com músicas já
preparadas e copiadas do desktop. Enquanto não houver servidor HTTP, não há
comunicação automática entre as duas máquinas.

---

## Passo 2: usar

Ative o ambiente antes, toda vez:

```
E:\karaoke\.venv-server\Scripts\activate.bat
```

Confira que o algoritmo está de pé:

```
python E:\karaoke\karaoke-slice\test_slice.py
```

Prepare uma música:

```
python E:\karaoke\karaoke-slice\prepare.py "E:\Musicas\x.flac" --out E:\karaoke\preparado
```

Veja os dispositivos de áudio:

```
python E:\karaoke\karaoke-slice\sing.py --list-devices
```

Cante, **com fone de ouvido**:

```
python E:\karaoke\karaoke-slice\sing.py E:\karaoke\preparado
```

---

## Verificar a qualquer momento

```
python E:\karaoke\karaoke-setup\verify.py --client
python E:\karaoke\karaoke-setup\verify.py --server
python E:\karaoke\karaoke-setup\verify.py --server --warm-models
```

Sai com código 1 se algo essencial estiver faltando, então serve em script.

---

## Por que existe uma verificação separada

Porque o `pip install torch` **instala a versão CPU sem dar erro nenhum** quando
o índice está errado ou a variante de CUDA não tem wheel para a sua combinação
de Python e sistema. Nada reclama. O Demucs simplesmente passa a levar minutos
por música em vez de segundos, e isso só aparece semanas depois como "está
lento".

O `verify.py` confere explicitamente:

1. Se o torch foi **compilado** com CUDA (`torch.version.cuda`)
2. Se `torch.cuda.is_available()` devolve True
3. Se uma multiplicação de matriz **realmente executa** na GPU

E também o ffmpeg, os dispositivos de áudio e o `fpcalc`, que é opcional.

---

## Observações

**Python:** a faixa segura é 3.11 ou 3.12. Versões muito novas costumam demorar
a ter wheel de torch e demucs publicado, e a instalação falha com "no matching
distribution". O `verify.py` avisa se a sua versão estiver fora da faixa.

**fpcalc (Chromaprint):** opcional, melhora o catálogo com identificação
automática de música. `winget install AcoustID.Chromaprint`. Sem ele a ingestão
segue com tags e nome do arquivo.

**Fone de ouvido:** recomendado para cantar. Com caixa de som, o microfone capta a
própria música e a pontuação pode sair errada. No app a nota vale mesmo assim, com
um sinal no ranking; o `sing.py` só avisa no fim.

---

## Em outro computador (para um amigo)

```
E:\karaoke\.venv-client\Scripts\python.exe E:\karaoke\karaoke-setup\gerar-pacote-amigo.py
```

Gera `dist\karaoke-amigo.zip` com o programa inteiro (app e preparo de músicas),
sem músicas, banco, fotos, configurações nem o PIN desta casa. O amigo
descompacta numa pasta fixa e dá dois cliques em `INSTALAR.bat`: o instalador
(`karaoke-setup\amigo\instalar.ps1`) instala Python 3.13 e ffmpeg pelo winget
se faltarem, cria os dois ambientes com as versões de `requisitos-*.txt`,
escolhe o PyTorch para placa NVIDIA ou para processador, pede um PIN novo e
cria o atalho "Karaoke". O preparo escolhe sozinho entre placa e processador
(`--device auto`). Instruções para o amigo em `LEIA-ME.txt`.
