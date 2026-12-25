# Karaokê

Aplicativo de karaokê para Windows, de uso doméstico, feito para festa com
vários cantores. Projeto pessoal, não comercial.

O que ele faz:

- **Prepara qualquer música sozinho.** A partir de um arquivo de áudio, separa
  voz e instrumental, extrai a melodia de referência, busca e sincroniza a letra
  palavra por palavra, calcula a dificuldade e gera a capa.
- **Avalia o canto de verdade.** Compara altura, ritmo, estabilidade e dinâmica
  de quem canta com a voz original da gravação, ao vivo, enquanto a música toca.
- **Sua voz no fone** junto com a música, com eco de estúdio e afinador
  automático (só no fone; a nota usa a voz sem efeito).
- **Cinco níveis de dificuldade**, de Muito fácil a Muito difícil, cada um com
  o seu ranking: um 90 no fácil não passa na frente de um 58 no difícil.
- **Ranking entre pessoas**, da festa ou de sempre, e **dupla** com dois microfones.
  Com caixa de som a nota também vale, e leva um sinal no ranking.
- **Fila pelo celular.** Os convidados leem um QR, escolhem a música, entram na
  fila, tiram uma foto opcional e veem o ranking. O celular avisa quando a vez
  chega, e quem mudou de ideia desiste do próprio pedido. Também dá para deixar
  um comentário ou avisar de um erro, que só quem tem o PIN lê.
- **Aguenta queda de internet.** Com a biblioteca no desktop de casa, a música
  que já foi baixada toca mesmo sem conexão, e a nota sobe quando ela volta.

## Telas

Capturas do app com dados de demonstração (nomes fictícios, sem fotos de
convidados).

**Cantando:** a melodia original em barras, a voz de quem canta em rosa por
cima, a letra palavra por palavra e a nota parcial.

![Tela de execução](karaoke-docs/imagens/execucao.png)

**Fim da música:** nota geral, afinação, ritmo, estabilidade e cobertura, o lugar
no ranking e o QR para entrar na fila.

![Fim de música](karaoke-docs/imagens/fim-de-musica.png)

| Biblioteca | Fila e QR |
|---|---|
| ![Biblioteca](karaoke-docs/imagens/biblioteca.png) | ![Fila e QR](karaoke-docs/imagens/fila.png) |
| **Ranking** | **Teste de microfone** |
| ![Ranking](karaoke-docs/imagens/ranking.png) | ![Teste de microfone](karaoke-docs/imagens/teste-de-mic.png) |

**No celular dos convidados**, depois de ler o QR: entrar com o nome (e uma
foto opcional), pedir a música, buscar e baixar uma que não está na
biblioteca, acompanhar o ranking e deixar um feedback. Cada coisa tem a sua aba.

| Entrar | Músicas | Baixar | Ranking | Feedback |
|---|---|---|---|---|
| <img src="karaoke-docs/imagens/celular-entrar.jpg" width="160"> | <img src="karaoke-docs/imagens/celular-busca.jpg" width="160"> | <img src="karaoke-docs/imagens/celular-baixar.jpg" width="160"> | <img src="karaoke-docs/imagens/celular-ranking.jpg" width="160"> | <img src="karaoke-docs/imagens/celular-feedback.jpg" width="160"> |

**Configurações > Áudio:** retorno da voz, eco, afinador e dificuldade.

![Configurações de áudio](karaoke-docs/imagens/configuracoes-audio.png)

A aba de microfone está em [karaoke-docs/imagens/configuracoes.png](karaoke-docs/imagens/configuracoes.png).

## Como funciona

```
 Desktop (GPU)                          Notebook (onde a festa acontece)
 ┌──────────────────────────┐ Tailscale ┌──────────────────────────────┐
 │ karaoke-server/api.py    │◄─────────►│ karaoke-client (PySide6/QML) │
 │ preparo: Demucs, CREPE,  │  pacotes  │ toca, capta o microfone,     │
 │ letra (LRCLIB, MMS,      │  prontos  │ pontua em tempo real         │
 │ Whisper), capas          │           │ página dos convidados (QR)   │
 └──────────────────────────┘           └──────────────┬───────────────┘
                                                       │ Wi-Fi local
                                                  celulares dos convidados
```

Regra que manda na arquitetura: **microfone e playback ficam na mesma
máquina**; o áudio do microfone nunca cruza a rede. O servidor só prepara e
entrega as músicas. Tudo também roda numa máquina só (modo local), que é o uso
mais comum no desktop.

## Pastas

| Pasta | O que é |
|---|---|
| `karaoke-client/` | O app: telas em QML, motor de áudio, biblioteca, página dos convidados |
| `karaoke-server/` | Banco, fila de tarefas, fontes de música e a API usada pelo notebook |
| `karaoke-slice/` | Preparo de uma música (`prepare.py`, `lyrics.py`) e o canto pelo terminal (`sing.py`) |
| `shared/` | Pontuação (`scoring.py`) e detector de altura (`yin.py`), usados por todos |
| `karaoke-setup/` | Instaladores do desktop e do notebook e o gerador do zip do notebook |
| `karaoke-docs/` | Documentação completa (ver abaixo) |
| `*.bat` | Atalhos de clicar: `karaoke`, `ligar servidor`, `preparar ambiente`, `karaoke_ext` |
| `preparacao-ambiente/` | O que levar e clicar: `Fora da rede/` (zip e tutorial do notebook, copiados pelo gerador) e `Servidor/` (atalhos numerados de ligar, desligar e conferir o servidor) |
| `Tutorial instalação fora da rede.html` | Passo a passo do notebook; fonte única (o gerador copia para o zip e para `preparacao-ambiente`) |

Ficam **fora do repositório** (ver `.gitignore`): ambientes Python
(`.venv-*`), músicas e pacotes preparados (`musicas/`, `pacotes/`,
`preparado/`, direito autoral), bancos e fotos dos convidados (`data/`),
configurações locais (`settings.json`), o resumo do PIN (`pin-padrao.json`),
logs e zips gerados. Também ficam fora a `lixeira/` (o que o app remove vai para lá, recuperável),
a `rollback/` (volta para antes das correções de 22/12/2026 e dos ajustes de
22 e 23/12/2026, cada uma com `LEIA-ME.txt`)
e a cópia instalada do notebook em `preparacao-ambiente/Fora da rede/karaoke-notebook/`.

Na pasta `preparado/` fica um pacote de música usado como biblioteca e pelos
testes automáticos; não renomeie (o app, o servidor e os manuais usam o nome).

## Instalar e usar

Requisitos do desktop: Windows 10 ou 11, Python 3.13, placa NVIDIA (testado na
RTX 3060 com 12 GB) para preparar músicas. O notebook não precisa de GPU.

1. **Desktop:** `karaoke-setup\install-server.bat` e
   `karaoke-setup\install-client.bat` criam `.venv-server` e `.venv-client`.
   Detalhes em `karaoke-setup/README-INSTALAR.md`.
2. **Abrir o app no desktop:** `karaoke.bat`.
3. **Músicas:** arraste um arquivo de áudio para a janela ou coloque em
   `musicas/`; o app prepara sozinho (alguns minutos por música na GPU). Também
   há busca no Internet Archive e no Jamendo, fontes com licença aberta.
4. **Fora de casa (notebook):** `Tutorial instalação fora da rede.html`. Em
   resumo: `ligar servidor.bat` no desktop, o zip de
   `karaoke-setup/gerar-pacote-notebook.py` no notebook, `preparar ambiente.bat`
   e `karaoke_ext.bat`.

O PIN que protege "Remover música" não está no repositório. Numa instalação
nova, crie um em Configurações > Músicas.

## Testes

```powershell
cd karaoke-client; ..\.venv-client\Scripts\python.exe test_client.py
cd karaoke-slice;  ..\.venv-server\Scripts\python.exe test_slice.py
cd karaoke-server; ..\.venv-server\Scripts\python.exe test_server.py
```

Hoje: 341 verificações no cliente (as partes rodam em paralelo, cerca de 1 min;
`test_client.py fila pin` roda só essas partes), 69 no servidor e 13 na fatia,
sobre 15 performances sintéticas. Todas passando em 23/12/2026.

## Documentação

Comece por `karaoke-docs/INDEX.md`.

| Documento | Para quê |
|---|---|
| `karaoke-docs/MANUAL.md` | Como instalar e usar, passo a passo |
| `karaoke-docs/PROJETO.md` | O que é, por que cada decisão, estado atual e pendências |
| `karaoke-docs/TECNICO.md` | Cada módulo, fórmula, campo do banco e constante |
| `karaoke-docs/FRONTEND.md` | Stack, design e arquitetura de tempo real do app |
| `karaoke-docs/AGENTE.md` | Regras para quem (pessoa ou IA) continuar o código |
| `karaoke-docs/NOVA-FONTE-DE-MUSICA.md` | Passo a passo e prompt para pedir a um agente uma nova fonte de busca e download |
| `karaoke-docs/AVALIACAO-2026-12-22.md` | Avaliação do app por área, com medidas e o que fazer antes da próxima festa |
| `*/README.md` | Decisões e uso de cada pacote |

## Limitações conhecidas

- A pontuação **ainda não foi calibrada com voz humana real**; os pesos são
  plausíveis, não medidos.
- Letra: nenhuma fonte é completa. O app transcreve o que falta e avisa os
  trechos de voz que continuam sem letra; dá para colar a letra certa em
  Biblioteca > Letra.
- O tom pode ser mudado antes de começar a música. Mudança de andamento não existe.
