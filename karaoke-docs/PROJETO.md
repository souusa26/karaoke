# PROJETO.md

**Memória do projeto.** Registra o que o software é, por que cada decisão foi
tomada, o que já existe e o que ainda não. Quem ler este arquivo sozinho deve
sair com noção completa do projeto sem precisar da conversa original.

Última atualização: 11 de dezembro de 2026.

---

## 1. O que é

Aplicativo de karaokê para Windows, de uso doméstico e local, com quatro
características que o diferenciam de um player de playback comum:

1. **Avaliação fiel de canto.** Compara a altura, o ritmo, a estabilidade e a
   dinâmica de quem canta contra a melodia real da gravação original, extraída
   automaticamente. Não é pontuação decorativa.
2. **Preparo automático de músicas.** A partir de um arquivo de áudio, gera
   sozinho o instrumental, o vocal isolado, a letra sincronizada, a referência
   de melodia e o banner da música.
3. **Ranking entre pessoas**, pensado para festa com vários cantores.
4. **Fila colaborativa.** Convidados entram pelo celular, escaneando um QR, e
   adicionam músicas e se põem na fila para cantar.

Não é produto comercial. É um projeto pessoal de uso doméstico.

---

## 2. Contexto físico

Entender isto é pré-requisito para entender a arquitetura. Quase toda decisão
de desenho decorre daqui.

| Elemento | Onde fica |
|---|---|
| Desktop (servidor) | Numa rede, com a GPU. Processa as músicas. |
| Notebook (cliente) | Em **outra** rede, onde a festa acontece. Toca e captura. |
| Celulares dos convidados | Na mesma rede Wi-Fi do notebook. |
| Ligação entre as duas redes | Tailscale (WireGuard, rede mesh privada). |

**Hardware do desktop:** Ryzen 7 5700X (8 núcleos, 16 threads), 32 GB de RAM,
RTX 3060 com 12 GB de VRAM. Banda de upload confirmada como suficiente pelo
usuário.

---

## 3. A regra que governa a arquitetura

> **Microfone e playback precisam estar na mesma máquina. Áudio de microfone
> nunca cruza a rede.**

Soluções de desktop remoto (Parsec, Moonlight, RDP) com encaminhamento de
microfone foram descartadas por isso: o áudio passa por codec e buffer de
jitter, e a latência varia a cada pacote. A calibração de offset fica inútil
porque o atraso muda durante a própria música, e o scoring de ritmo vira ruído.

A consequência direta é a divisão cliente/servidor descrita a seguir.

---

## 4. Divisão de responsabilidades

### Servidor (desktop com a 3060)

- Biblioteca, banco SQLite, ranking
- Ingestão completa: Demucs, CREPE, LRCLIB, WhisperX, banner
- Cálculo **oficial** da pontuação
- API REST e WebSocket

### Cliente (notebook, executável nativo)

- Playback do instrumental
- Captura de microfone
- Detecção de altura em tempo real, **só para feedback visual**
- Renderização de letras e barras de afinação
- Serve a página da festa para os celulares

### O que trafega na rede

Antes da música, o pacote completo (instrumental, letras, notas, banner). Depois
da música, o contorno de altura do usuário. **Durante a performance, nada.**

---

## 5. Decisões de arquitetura, com o porquê

Esta seção é o coração do documento. Várias decisões mudaram ao longo do
projeto, e o registro do motivo é o que impede refazer o caminho errado.

### 5.1 Cliente nativo, não navegador

**Decidido:** executável Python com PySide6/QML, empacotado com PyInstaller.

**Por quê:**
- WASAPI em modo exclusivo entrega 5 a 15 ms de latência, contra 20 a 50 ms do
  navegador
- `IAudioClient::GetStreamLatency` reporta a latência real de entrada, que o
  navegador não expõe. A calibração deixa de ser estimativa mais slider
- Reaproveita o mesmo código Python de detecção de altura do servidor, sem
  reimplementar YIN em WebAssembly
- Cache em disco de verdade, que importa muito em WAN
- Sem briga com AGC e supressão de ruído do navegador

**O que torna o custo baixo:** o cliente **não precisa de ML**. Toda a carga
pesada acontece na ingestão, no servidor. O cliente só faz detecção de F0 em
tempo real sobre voz monofônica, que é DSP clássico em numpy. Bundle estimado
entre 150 e 250 MB. O inferno de empacotar torch com CUDA fica no servidor, que
nunca sai da máquina do usuário e portanto nunca precisa ser empacotado.

### 5.2 Tailscale sem Funnel para o uso normal

**Decidido:** tailnet comum entre desktop e notebook. HTTP simples dentro do
túnel, porque o WireGuard já criptografa fim a fim. Sem certificado, sem
`mkcert`, sem exigência de contexto seguro.

**Correção importante registrada:** Tailscale não dá IP público. Dá uma rede
mesh privada. Exposição pública seria o Funnel, e não é necessário quando as
duas pontas pertencem ao usuário.

### 5.3 Página da festa servida pelo cliente, não pelo Funnel

**Decidido:** o notebook sobe um HTTP local, o QR aponta para
`http://192.168.x.x:8080/?s=CODIGO`, e os celulares falam direto com ele. O
notebook repassa ao desktop, pelo tailnet, o que precisar.

**Por quê:** os convidados estão fisicamente com o notebook, na mesma Wi-Fi.
O desktop é que está longe.

Ganhos: zero exposição pública, sem limite de banda, latência de rede local, e
se o túnel cair a fila de cantores continua funcionando (só não dá para baixar
música nova). Como ninguém usa microfone pelo celular, não há exigência de
HTTPS.

**Por que o Funnel não serve como padrão:**
- Só escuta nas portas 443, 8443 e 10000
- Tráfego sujeito a limites de banda não configuráveis, porque tudo atravessa
  os relays do Tailscale
- Ainda em beta, e exige atributo de nó `funnel` na política do tailnet
- Expõe um serviço do desktop doméstico à internet. O endereço `.ts.net`
  aparece em logs de Certificate Transparency, e o QR circula em print de
  WhatsApp depois da festa

**Quando o Funnel vale:** Wi-Fi com isolamento de clientes (alternativa melhor:
hotspot no notebook), ou alguém fora da festa querendo deixar música na fila.
Deixar o código preparado para os dois transportes.

### 5.4 Aquisição de músicas

**Decidido:** interface `AudioSource` plugável. Arquivo local como fonte
principal. Jamendo e Internet Archive como fontes remotas. **Sem provider de
YouTube.**

**Por quê, em duas camadas independentes:**

*Termos de uso:* o YouTube proíbe download por fora dos recursos da própria
plataforma, e isso vale mesmo para vídeos com licença Creative Commons.
Filtrar por música sem copyright resolve a questão autoral e não resolve a
contratual.

*Qualidade técnica, que no caso deste projeto pesa mais:* o áudio do YouTube é
lossy (tipicamente Opus a 160 kbps) e com frequência é recompressão de algo que
já era lossy. O Demucs foi treinado em áudio full band. Em fonte comprimida, o
resíduo de voz que sobra no instrumental fica mais audível, e resíduo de voz no
playback é exatamente o que arruína karaokê. Além disso, o CREPE sobre vocais
degradados devolve contorno de F0 mais ruidoso, o que piora a referência de
pontuação na raiz.

*Fontes escolhidas:*
- **Jamendo.** API REST documentada, `client_id` gratuito. Desde fevereiro de
  2021 retorna o campo `audiodownload_allowed`, booleano que informa se o
  artista autoriza download. Desde abril de 2022, quando esse campo é falso, o
  campo `audiodownload` volta como string vazia. O parâmetro `audioformat=flac`
  serve a faixa sem perda, ideal para alimentar o Demucs.
- **Internet Archive.** Sem chave, `advancedsearch.php` em JSON, download
  direto. Domínio público mais o Live Music Archive.
- **Free Music Archive está fora:** a própria FMA informa que desligou a API por
  carga de servidor.

O provider de YouTube permanece como ponto de extensão em `providers/_contrib/`,
caso o usuário decida seguir por lá.

**Atualização em 11/12/2026, decisão do usuário:** depois de ouvir as duas
camadas acima, o usuário pediu o YouTube como fonte. Implementado em
`providers/youtube.py` (embutido, não em `_contrib/`), falando com uma API
local em Go (api-golang-music-download-youtube) que guarda a chave do Google e
baixa com yt-dlp + ffmpeg. Regras:
- só busca se o endereço da API estiver em Configurações > Músicas;
- a API não informa licença, então todo resultado sai baixável
  (`may_fetch=True`) e com licença "YouTube (licenca nao verificada, uso
  pessoal)", nunca com uma licença inventada;
- o áudio chega em MP3. O aviso de qualidade da seção acima continua valendo:
  quando a mesma música existir no Jamendo ou em arquivo local, prefira essas.

**Atualização 2, em 11/12/2026, decisão do usuário:** a busca na internet passa
a usar **só o YouTube**. Jamendo e Internet Archive saíram de
`registry.BUILTIN` (os arquivos continuam em `providers/` para religar) e o
campo do Jamendo ficou oculto em Configurações. Sem endereço salvo, o app
assume a API em `http://localhost:8090`. A biblioteca local (`local_files`,
`musicas/`) não muda.

**Atualização 3, em 11/12/2026, decisão do usuário:** a busca dos convidados
pelo QR code (`engine/open_library.py`) também passou a usar só o YouTube.
Continua sem aprovação do anfitrião, com os limites de 2 downloads simultâneos,
3 por pessoa e 12 minutos, e pode ser desligada em Configurações > Músicas. O
usuário foi avisado de que cada busca gasta ~115 unidades da cota diária.

### 5.5 Disponibilidade progressiva

**Decidido:** flags separadas (`playable`, `has_lyrics`, `has_reference`,
`has_banner`) em vez de um campo `stage` sequencial.

**Por quê:** o preparo não é linear. A letra chega do LRCLIB em segundos, a
separação leva dezenas. Uma música pode estar cantável sem nota, ou com letra e
sem instrumental.

Caminho crítico até a música estar completa, com Demucs rápido:

| Etapa | Tempo | Libera |
|---|---|---|
| Fingerprint e metadados | 2 a 5 s | Aparece no catálogo |
| LRCLIB (em paralelo) | 1 a 3 s | Letra sincronizada |
| Demucs `htdemucs` | 10 a 20 s | **Já dá para cantar** |
| CREPE no vocal isolado | 5 a 10 s | **Pontuação habilitada** |
| Banner | 2 s | Cosmético |

Total do caminho feliz: 30 a 40 segundos. Os números maiores (`htdemucs_ft` e
WhisperX) ficam fora do caminho crítico de propósito.

### 5.6 Duas vias de qualidade

- **Via rápida:** `htdemucs` puro, letra do LRCLIB. Sob demanda.
- **Via de qualidade:** `htdemucs_ft` e, se faltou letra ou se quiser timing por
  palavra, WhisperX com forced alignment. Só em ociosidade, substituindo os
  arquivos ao terminar.

A música melhora sozinha depois, sem ninguém esperar. Versionar os arquivos para
o cliente saber que o cache dele caducou.

### 5.7 Fila com prioridades

`URGENT(0)` música pedida para cantar agora · `SESSION(1)` fila da sessão ·
`UPGRADE(2)` melhoria de qualidade · `BATCH(3)` reprocessamento em massa.

Regra: P2 e P3 nunca atrasam P0. Como cada job dura segundos a pouco mais de um
minuto, preempção no fim da faixa corrente basta. Não complicar com checkpoint
no meio do Demucs.

**Escalonamento da festa:** a pessoa pode entrar na fila de cantores com música
ainda não baixada, e a prioridade do download segue a posição dela na fila. Se
chegar a vez e não estiver pronta, pula para o próximo e volta depois. Sem essa
regra, a festa trava esperando download.

### 5.8 Modelo de pontuação

**Decidido:** quatro dimensões somadas com peso, multiplicadas por dois fatores
de porteira.

```
aditivo = (0.55·afinação + 0.22·ritmo + 0.15·estabilidade + 0.08·dinâmica)
total   = 100 · aditivo · cobertura^0.8 · afinação^0.25
```

**Por que afinação e cobertura entram também como multiplicadores:** foi medido.
Com soma ponderada pura, cantar alturas aleatórias no ritmo certo tirava 47
pontos, e cantar três notas perfeitas calando o resto da música tirava 83. Numa
soma, zerar uma dimensão ainda deixa o resto do peso disponível. Como
multiplicador, caem para 23 e 39, que é o comportamento esperado de karaokê.

**Oitava é corrigida uma vez para a performance inteira, não por nota.** Homem
cantando música de mulher está certo. Corrigir por nota deixaria alguém pular de
oitava à vontade sem perder ponto.

**O offset de tempo é estimado por correlação cruzada e descontado.** Quem está
150 ms atrasado na música inteira sofreu latência de sistema, não errou o ritmo.
Erro de ritmo irregular continua sendo punido.

**Dinâmica é normalizada pelo percentil 90 de cada um.** Torna a medida
invariante a ganho, o que importa em festa, onde cada pessoa canta num volume e
não dá para ajustar a entrada a cada troca. Ela conta na nota e não aparece na
tela: nas 24 músicas cantadas de verdade ficou entre 0 e 38, barra vermelha para
todo mundo (22/12/2026).

### 5.9 Anti-fraude

**Decidido:** correlação entre energia do microfone e do playback, avaliada
**apenas nos trechos sem vocal** da referência.

**Por quê:** a versão ingênua, correlacionando na música inteira, foi medida e
dava 1.00 tanto para fraude quanto para performance honesta. Quem canta de
verdade também canta onde o vocal original canta. Nos trechos de introdução,
solo e intervalo entre frases, quem canta está calado e um microfone apontado
para a caixa não está. Com a correção, o teste dá 0.99 para fraude e 0.00 para
performance honesta.

Limiar atual: 0.6.

**Mudou em 22/12/2026: a nota vale e leva um sinal.** Até então a performance
acima do limite ficava marcada como `rejected` e saía do ranking. O uso é festa
entre amigos, e a regra tirou do ranking 2 das 24 músicas cantadas de verdade, uma
delas com 99% da letra cantada e nota 87. Agora a nota vale e leva o desenho de
uma caixa de som ao lado (`heard_speaker` no banco) no fim da música, no ranking
da TV e no do celular.

### 5.10 Monitoramento da própria voz

Com fone fechado a pessoa não escuta a própria voz, e quem não se escuta
desafina. Três saídas, em ordem de qualidade:

1. Fone aberto ou semiaberto, escuta acústica, latência zero
2. Monitoramento por hardware, se a interface ou mic USB tiver, latência zero
3. Monitoramento por software, encaminhando a entrada para a saída

A opção 3 tem limite: acima de uns 15 ms a própria voz soa estranha, acima de
25 ms atrapalha. Implementar, mas avisar na tela e recomendar as opções 1 ou 2.

*Feito em 11/12/2026* (pedido do usuário): retorno por software com eco de
estúdio e afinador automático, ligado por padrão, em Configurações > Áudio.
Efeitos só no fone; a nota usa o microfone cru.

Fone de ouvido também elimina o eco acústico, o que tira do escopo o módulo de
cancelamento de eco que chegou a ser considerado.

### 5.11 Calibração de latência

Com fone não existe loopback acústico, então não dá para medir o round-trip
tocando um click e gravando. Caminho adotado:

- Latência de saída: lida do driver
- Latência de entrada: estimativa inicial mais slider manual, como fazem os
  jogos de ritmo
- Refino automático: ao fim de cada música, a correlação cruzada entre o
  contorno do usuário e o da referência revela o offset. Acumular essa medida e
  convergir o valor armazenado ao longo das sessões, sem aplicar na nota da
  música corrente

Configurações salvas **por dispositivo**, não globalmente. Trocar de fone não
pode zerar a calibração.

### 5.12 Modo festa

**Decidido:** vários cantores revezando no mesmo notebook, com fila de cantores,
escolha de perfil antes de cada música e ranking entre pessoas.

Consequências no schema: tabela `singers`, `performances` ligando música e
cantor, `session_queue` com os dois juntos.

**Tom preferido por cantor** é salvo, com precedência por música sobre a
preferência geral. Em festa, homem e mulher cantando a mesma música precisam de
tons diferentes, e ninguém quer reconfigurar isso toda vez.

**Nomes são normalizados** (minúsculas, sem acento, espaços colapsados). Sem
isso, "João", "joao" e "JOAO " viram três pessoas no ranking, o que acontece na
primeira meia hora.

**Ranking por melhor nota, não por média.** Em festa a pessoa canta uma vez bem
e três vezes de brincadeira, e a média pune quem se divertiu.

### 5.13 Normalização de qualquer fonte

Toda entrada, venha de onde vier, passa pela mesma esteira antes do pipeline:

```
staging → ffprobe (valida) → ffmpeg (WAV 44.1 kHz estéreo canônico)
        → Chromaprint → AcoustID + MusicBrainz → dedup → pipeline
```

É o que permite que um arquivo chamado `track07.mp3` com tag vazia acabe na
biblioteca com metadado correto e capa, igual a uma faixa vinda de uma API. Sem
essa etapa, cada fonte produz uma qualidade de catálogo diferente.

**Dedup em duas camadas:** `content_hash` (SHA-256 do PCM canônico) pega
reimportação exata do mesmo arquivo. Fingerprint acústico pega a mesma música em
formatos diferentes, porque o PCM de um MP3 e de um FLAC da mesma faixa não é
igual.

### 5.14 Três portas de entrada local

1. **Upload em lote pelo cliente**, com seleção de pasta inteira, fila
   sequencial e retomada. É a principal, porque o desktop está em outra rede
2. **Pasta vigiada no servidor**, conveniência para quando o usuário estiver na
   máquina. Taildrop ou SMB pelo tailnet resolvem o transporte
3. **Varredura sob demanda** de um caminho informado

As três desembocam no mesmo staging.

### 5.15 Empacotamento

CUDA direto, sem DirectML, porque a GPU é conhecida e o servidor nunca sai da
máquina do usuário. Servidor: venv mais script de inicialização, opcionalmente
NSSM para rodar como serviço do Windows. Cliente: PyInstaller, sem ML.

---

## 6. Estado atual

Atualizado em 23/12/2026. O detalhe de cada pacote está no README dele.

### 6.1 Construído e testado

| Pacote | O que tem | Testes |
|---|---|---|
| `shared` | `scoring.py` (avaliação, pura) e `yin.py` (detector de altura em tempo real, pior erro 0,4 cents, 0,29 ms por quadro) | via `test_slice.py` |
| `karaoke-slice` | `prepare.py` (Demucs, CREPE, banner, dificuldade), `lyrics.py` (LRCLIB, alinhamento MMS por palavra, transcrição dos trechos sem letra com faster-whisper, versão 2), `sing.py` | 13 verificações sobre 15 performances sintéticas |
| `karaoke-server` | `db.py`, `jobs.py`, providers (pasta local, Internet Archive, Jamendo), ingestão, `api.py` (aiohttp: catálogo, arquivos, preparo, upload, busca, refazer letra) | 69 verificações |
| `karaoke-client` | App PySide6/QML: teste de mic, execução com pontuação ao vivo, fim de música, biblioteca (capas, prévia, blocos ou lista, ordem por artista, título ou recentes, aviso e editor de letra), fila e página dos convidados por QR (foto, ranking e feedback no celular), ranking, configurações, dupla com dois microfones, remoção com PIN, preparo local, busca na internet, modo servidor pelo Tailscale, voz no fone com eco e afinador, cinco níveis de dificuldade com ranking próprio, tom antes de começar, controle pelo celular, festa que continua sem internet ou com o som que cai | 341 verificações |
| `karaoke-setup` | Instaladores do desktop e do notebook, gerador do `dist\karaoke-notebook.zip` | manual |

Medido com voz isolada das próprias músicas, não com gente cantando: a
pontuação ainda não foi calibrada com voz humana real (seção 9).

### 6.2 Não construído

- **Mudança de andamento** (exige reprocessar o instrumental). O tom já muda
  antes de começar a música.
- **Modo "fila ativa"** do pedido 8.1 A (hoje há "Próximo da fila" no fim da
  música e "Passar a vez" na tela da fila, sem seguir sozinho).
- **Calibração da pontuação com voz real** (vale também para os níveis de
  Difícil a Muito fácil, criados com valores escolhidos, não medidos). Em
  22/12/2026 o ritmo foi corrigido (versão 2 da nota, seção 7).
- **Repertório popular por fonte legal:** Internet Archive e Jamendo quase não
  têm sucessos; músicas compradas entram por arrastar o arquivo para o app.
  Baixadores de YouTube foram recusados (termos do YouTube, direito autoral e
  código de fonte não confiável).

### 6.3 Bugs encontrados e corrigidos durante a validação

Registrados porque são o tipo de erro que volta se alguém reescrever as partes:

1. **Função de diferença do YIN somava energia de janela de tamanho variável.**
   `term2` usava `cs[tau_max + w] - cs[:tau_max]` em vez de
   `cs[taus + w] - cs[taus]`. Causava erro de oitava e sub-harmônico em tudo
   acima de C4. Um G5 era detectado como G3.
2. **Sinal do offset de tempo invertido.** A correção de latência piorava o
   alinhamento em vez de consertar.
3. **Dinâmica comparava índice com índice**, ignorando o deslocamento de tempo.
   Quem cantasse com latência levava 10 em dinâmica mesmo cantando certo.

---

## 7. Resultado da validação do scoring

```
caso                        TOTAL | af   rit  est  din  cob
perfeita                     99.6 | 100.0 98.0 100.0 100.0 100.0
oitava abaixo                99.6 | 100.0 98.0 100.0 100.0 100.0
oitava acima                 99.6 | 100.0 98.0 100.0 100.0 100.0
25 cents de desvio           86.9 |  84.1 98.0 100.0 100.0 100.0
50 cents de desvio           60.5 |  49.9 98.0 100.0 100.0 100.0
meio tom acima               24.0 |   6.2 98.0 100.0 100.0 100.0
um tom acima                  2.8 |   0.0 98.0 100.0 100.0 100.0
tremido leve                 96.9 |  99.4 98.0  85.2 100.0 100.0
tremido forte                79.1 |  91.3 98.0   8.2 100.0 100.0
atraso fixo 150ms            99.6 | 100.0 98.2 100.0  99.5 100.0
ritmo erratico               86.3 |  95.9 78.8  88.9  47.0 100.0
pula 30% das notas           79.1 | 100.0 98.1 100.0 100.0  75.0
pula 70% das notas           39.2 | 100.0 97.7 100.0 100.0  31.2
sem dinamica                 91.6 | 100.0 98.0 100.0   0.0 100.0
alturas aleatorias           22.6 |   5.2 98.0 100.0 100.0 100.0
```

Versão 2 da nota (22/12/2026). Na versão 1 o ritmo comparava notas ligadas, que
não têm ataque próprio, com o ataque de uma nota vizinha. Elas são 74% das notas
das 39 músicas, e por isso a voz original contra ela mesma tirava 54 de ritmo.
Agora só conta a nota em que o próprio original ataca. Medido em 38 músicas, no
Muito difícil, do ritmo e do total:

| Quem canta | Ritmo, versão 1 e 2 | Total, versão 1 e 2 |
|---|---|---|
| Igual ao original | 54 e 97 | 84 e 93 |
| Igual, emendando as respirações curtas | 53 e 75 | 84 e 89 |
| Frases 150 ms fora do tempo | 45 e 68 | 58 e 62 |
| Frases 300 ms fora do tempo | 43 e 61 | 48 e 51 |
| Amador (0,6 semitom, 120 ms, 15% sem cantar) | 45 e 70 | 36 e 40 |
| Outra música por cima | 41 e 43 | 8 e 8 |

Nenhum caso perdeu ponto. Notas antigas não foram recalculadas: continuam no
ranking com a versão em que foram feitas (`performances.scoring_version`).

---

## 8. Ordem de trabalho

Estado em 10/12/2026. "Modo local" quer dizer que funciona no cliente, com
banco local no mesmo formato do servidor, enquanto a API não existe (ver
`karaoke-client/README.md`).

| # | Item | Estado |
|---|---|---|
| 1 | **Worker** que consome a fila | Não feito |
| 2 | **API** com catálogo, upload, progresso | Feito em aiohttp (`karaoke-server/api.py`), para o notebook pelo Tailscale; reaproveita os módulos do cliente |
| 3 | **Cliente nativo**: player, captura, calibração, tela de teste | Feito |
| 4 | **Scoring no servidor**, com upload do contorno | Não feito (hoje a nota é calculada no cliente) |
| 5 | **Calibração dos pesos** com gravações reais | Não feito. Referência: a voz original, pelo detector ao vivo, tira 66 na versão 2 da nota (60 na versão 1) |
| 6 | **Letras automáticas** | Feito na fatia (`lyrics.py`: LRCLIB + alinhamento por palavra + verificação) |
| 7 | **Ranking, fila de sessão, banners** | Feito em modo local. Banner = capa (MusicBrainz/Cover Art Archive, Deezer de reserva), também como papel de parede |
| 9a | **Providers remotos** | Internet Archive feito e testado; Jamendo escrito, sem teste |
| 8 | **Página da festa** com QR | Feito em modo local; QR também no fim da música |
| 8b | **Dupla** com dois microfones | Feito; testado só em demonstração |
| 8c | **Remover música** com PIN | Feito; vai para `E:\karaoke\lixeira` |

### 8.1 Pedidos do usuário (10/12/2026)

**A. Fila ativa.** Quando a música atual acaba, abre a pontuação e, junto,
botões para seguir a fila adiante ou não.
- *Já existe:* a tela de fim de música abre sozinha e tem "Próximo da fila",
  "Cantar de novo" e "Ver detalhe". Desde 23/12/2026, "Passar a vez" na tela da
  fila deixa para depois quem saiu da sala.
- *Falta:* o modo "fila ativa" em si. Ligar e desligar a fila; ao fim da
  pontuação, mostrar quem vem a seguir e deixar escolher entre seguir, pular
  a pessoa ou parar a fila. Definir se segue sozinho depois de alguns segundos
  ou só com o botão (decisão do usuário, seção 9).

**B. Busca de música dentro do app.** Procurar e baixar a música sem sair da
aplicação. *Feito em modo local em 10/12/2026* (Internet Archive testado;
Jamendo escrito, falta o `client_id`). O texto abaixo é o registro do pedido.
- *Depende de:* itens 2 e 9 (API e providers remotos). Segue a decisão 5.4:
  as fontes previstas são Jamendo e Internet Archive.
- *Ponto em aberto:* o repertório popular (a música de teste, por exemplo)
  dificilmente está nessas fontes. Ver seção 9.

**C. Toda música baixada já vem com letra sincronizada.** Ao baixar, o preparo
emenda a busca da letra e o alinhamento por palavra, sem passo manual.
- *Já existe:* o `prepare.py` chama o `lyrics.py` no fim, com verificação da
  sincronia (39 de 52 linhas confirmadas na música de teste).
- *Falta:* ligar isso ao download do item B e ao worker do item 1, e mostrar
  na biblioteca o estado da letra ("sincronizada", "sem confirmação",
  "não encontrada").

**D. Botão "Atualizar biblioteca" nas Configurações.** Além de achar músicas
novas, procura letra para as músicas que estão sem e vincula direto à música.
- *Já existe:* "Atualizar biblioteca" em Configurações > Músicas (saiu da tela
  Biblioteca em 22/12/2026), que só registra pacotes novos. A preparação local
  de áudios novos existe pelo botão "Preparar" de cada cartão.
- *Falta:* varrer as pastas de entrada e preparar o que for novo; rodar o
  `lyrics.py` nos pacotes sem `lyrics.json` (e, opcionalmente, nos que têm
  poucas linhas confirmadas); mostrar o progresso. Pode ser feito já em modo
  local, sem esperar a API.

### 8.2 Roadmap (11/12/2026)

Ordem combinada com o usuário: primeiro a homologação, depois as festas
simultâneas, que serão construídas e testadas nela.

**E. Ambiente de homologação.** Hoje o desktop roda da mesma pasta em que o
código é editado: toda mudança vale na hora para o servidor real e o banco
real.
- *Proposta:* segunda pasta ligada ao mesmo repositório (`git worktree`, por
  exemplo `E:\karaoke-homolog`) no branch em teste; produção roda do `main`.
  Servidor de homologação em outra porta (por exemplo 8766), com banco e
  `data/` próprios; músicas compartilhadas (só leitura) para não duplicar.
  Atalho "ligar homologação" e, no notebook, escolher a qual servidor
  conectar.
- *Fluxo:* mudança vai para a homologação, o usuário testa, junta no `main`,
  produção atualiza.
- *Tamanho:* pequeno; scripts e configuração, quase sem mudar o código.

**F. Várias festas ao mesmo tempo (exemplo: 4 notebooks).** Cada notebook com
a sua festa, fila, QR e página do celular, todos no mesmo servidor.
- *Já existe:* tabelas `sessions` e `session_queue`; a fila já é separada por
  festa no banco.
- *Falta:* o servidor trabalha com uma festa ativa (`Library._session`) e
  todo RPC usa essa. Cada chamada precisa dizer de qual festa é (fila, próximo
  da vez, ranking da festa, página do celular, estado do vigia).
- *Preparo disputado:* uma GPU (RTX 3060), cerca de um minuto por música.
  Precisa de prioridade: a próxima música da fila de cada festa antes dos
  downloads do celular.
- *Rede:* cada música vai ao notebook em cerca de 11 MB (Ogg). Com 4 festas,
  a velocidade de envio da internet do desktop vira o limite. Não medida.
- *Ponto único de falha:* se o desktop cair, todas as festas ficam sem música
  nova (o app segue de pé com o que já está no cache).
- *Decisões do usuário:* ranking por festa, geral ou os dois; se as festas
  são todas do usuário ou de outras pessoas (neste caso: separar dados, PIN e
  ranking por festa).
- *Tamanho:* médio para grande. Depende do item E.

**G. Feedback pelo celular.** Uma aba na página do QR code com duas partes: um
campo para a pessoa escrever um feedback ou avisar de um erro, e uma opção para
ver os feedbacks, que exige PIN. *Feito em 23/12/2026.* Como funciona:
`karaoke-client/README.md`, "Feedback pelo celular e ordem das músicas".
- *Decisões do usuário (23/12/2026):* o PIN é o mesmo de quem organiza; o nome
  já vem preenchido e a pessoa pode tirar; sem foto nesta primeira versão. O
  número do PIN não fica neste documento nem no código: ele é definido em
  Configurações > Músicas, e o app guarda só um resumo, fora do repositório.
- *Ficou de fora, à espera de confirmação:* marcar na lista o que já foi
  resolvido; anexar sozinho a música em andamento e o tipo de celular; dar um
  número de versão ao app, que hoje não tem, para saber em qual versão o erro
  aconteceu; avisar quem organiza que chegou mensagem nova.

**H. Ordenar as músicas da biblioteca.** Um filtro na Biblioteca para escolher a
ordem: alfabética, por artista ou por músicas recentes. *Feito em 23/12/2026*, na
TV e na aba Músicas do celular. Mesma seção do README do cliente.
- *Decisões do usuário (23/12/2026):* "recentes" são as músicas que entraram há
  pouco na biblioteca, e não as cantadas há pouco; ao abrir vem por artista, até
  a pessoa escolher outra.
- *Corrigido junto:* nome que começa com acento ou letra minúscula ia para o fim
  da lista, depois do Z.

**I. Correções da festa simulada.** Oito agentes jogaram uma festa de mentira, da fila
ao ranking, e a lista ficou em 65 problemas: 2 graves, 34 médios e 29 leves. O usuário
escolheu aplicar as dez correções sugeridas. *Feito em 23/12/2026.* O que mudou:
`karaoke-client/README.md`, "Correções da festa simulada".
- *À espera de decisão do usuário:* (1) quem encerra a música antes do fim: baixar a
  nota conforme a parte cantada, ou manter e escrever "encerrada antes do fim" ao lado;
  (2) quem ficou em silêncio e ganhou nota porque o microfone ouviu a caixa: a nota
  segue valendo com o sinal, e a dúvida é só a frase do fim.
- *Ficou de fora:* o resto da lista, sem pedido até agora.
- *Falta:* repetir com aparelhos e vozes de verdade, incluindo puxar um cabo no meio
  da música.

**J. Ouvir a caixa de som.** O microfone de quem canta ligado na caixa, e a caixa só com
entrada: o microfone do notebook ouve a caixa e o programa desconta a música para dar a
nota só pela voz. *Feito em 24/12/2026*, a pedido do usuário, para uma festa no mesmo dia e
sem comprar nada. Vem desligado. Como funciona, medidas e limites:
`karaoke-client/README.md`, "Ouvir a caixa de som".
- *Falta:* testar com caixa, sala e microfones de verdade.
- *Fora:* dupla, que segue como sempre.

---

## 9. Pendências que exigem decisão ou ação do usuário

- **Teste do scoring com voz real.** Nunca foi feito. Os pesos estão em valores
  plausíveis, não calibrados. É a única forma de saber se o algoritmo serve.
  Rodar `prepare.py` numa música e cantar. O que importa não é o número
  absoluto, é se a ordem bate com a percepção
- **Tela de fim de música:** o que mostrar além da nota
- **Tratamento de falha por etapa:** LRCLIB sem a letra, MusicBrainz sem
  reconhecer, Demucs quebrando. A lógica de disponibilidade progressiva já
  cobre, falta definir o fallback de cada caso
- **Backup:** as stems são regeneráveis a partir dos originais, então salvar
  originais mais o SQLite basta. Vale lembrar que a biblioteca representa horas
  de GPU
- **Chave do AcoustID**, gratuita, se quiser identificação automática
- **`client_id` do Jamendo**, gratuito, quando chegar a hora dos providers
  remotos
- **Fila ativa (8.1 A):** ao acabar a pontuação, seguir sozinho para a próxima
  pessoa depois de alguns segundos, ou só quando alguém apertar o botão
- **Fontes da busca dentro do app (8.1 B):** Jamendo e Internet Archive cobrem
  música livre, não o repertório popular. Decidir se a busca fica só nessas
  fontes ou se entra outra fonte autorizada

---

## 10. Limitações conhecidas

- **Vibrato é punido.** A dimensão de estabilidade pune dispersão dentro da
  nota, e vibrato é dispersão. Vibrato controlado entre 4 e 8 Hz deveria ser
  premiado. O conserto é detectar a modulação periódica e excluí-la da medida
- **Ritmo em legato não é medido.** A dimensão de ritmo depende de detectar
  ataques, e trechos ligados não produzem ataque. Essas notas simplesmente não
  contribuem. O resultado reporta quantas contribuíram, em `notes_with_onset`
- **Calibração ausente.** Nenhum peso ou tolerância foi ajustado contra
  gravação real
