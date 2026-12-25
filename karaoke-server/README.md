# Espinha dorsal do servidor

Banco, fila de processamento e ingestão. Sem FastAPI ainda. Providers
`internet_archive` (testado contra a API real em 10/12/2026), `jamendo`
(escrito pela documentação, não testado: falta `client_id`) e `youtube`
(por uma API local em Go, ver abaixo), com HTTP em
`providers/net.py`. Esta camada não executa Demucs nem CREPE: ela decide o que processar,
em que ordem, e registra o que aconteceu.

A separação é proposital. Com a fila entregando jobs em vez de executá-los,
todo o escalonamento fica testável sem GPU, sem rede e sem Demucs instalado.
`test_server.py` roda em segundos e cobre 69 verificações.

## API para o notebook (10/12/2026)

`api.py` (aiohttp) expõe a biblioteca do desktop para o cliente do notebook
pela rede do Tailscale. Roda com o `.venv-client`, porque reaproveita os
módulos do cliente (biblioteca, preparo, capas, busca). Escuta só em
127.0.0.1 e no IP do Tailscale, porta 8765; não escuta na rede local.

| script | o que faz |
|---|---|
| `iniciar-servidor.ps1` | Sobe a API escondida (pythonw); não sobe de novo se já responde |
| `parar-servidor.ps1` | Encerra a API |
| `instalar-inicio-automatico.ps1` | Como administrador: tarefa "Karaoke Servidor" no logon e regra de firewall só para 100.64.0.0/10. `-Remover` desfaz |

Log em `logs/api.log`. Rotas: `/api/health`, `/api/state`, `/api/rpc` (lista
fechada de métodos), arquivos da música (`?fmt=ogg`; `?flac=1` para notebook com
versão antiga), preparo, upload, busca, download e capas.

O áudio comprimido fica em `data/transfer`, um por música. Pode ser apagado: o
servidor refaz quando alguém pede. Pedido de alteração vindo de página aberta no
navegador é recusado (403); o app não é afetado. O banco ganha uma cópia por dia
de uso em `karaoke-client/data/backup`.

## Arquivos

| arquivo | papel |
|---|---|
| `db.py` | Schema SQLite e acesso. Músicas, cantores, performances, jobs, fila de sessão. |
| `jobs.py` | Fila com prioridades e dependências. Não executa nada. |
| `providers/base.py` | Contrato das fontes de música. |
| `providers/registry.py` | Descoberta, roteamento de link, busca federada. |
| `providers/local_files.py` | Pasta vigiada, upload, varredura. |
| `ingest/normalize.py` | ffmpeg para o formato canônico, hash de conteúdo. |
| `ingest/fingerprint.py` | Chromaprint e AcoustID, opcionais. |
| `test_server.py` | Valida tudo sem GPU e sem rede. |

```bash
python test_server.py    # precisa de ffmpeg no PATH
```

## Decisões que valem saber

**Disponibilidade é representada por flags separadas, não por um estágio único.**
O preparo não é linear: a letra chega do LRCLIB em segundos, a separação leva
dezenas. Uma música pode estar cantável sem nota, ou com letra e sem
instrumental. Cada job concluído levanta a flag correspondente.

**A fila entrega jobs, não executa.** Quem executa é o worker, que ainda não
existe. É o que permite testar preempção, dependência e cascata de falha sem
nenhuma dependência pesada instalada.

**Falha permanente cancela a subárvore.** Sem isso, um download que falhou
deixa normalize e separate pendentes para sempre, e a fila parece travada sem
motivo visível. O teste cobre esse caso.

**`bump` nunca rebaixa.** Quando alguém põe uma música na fila de cantores, a
posição manda na prioridade do download. Mas rebaixar faria uma música já
urgente voltar para trás ao ser enfileirada por outra pessoa.

**Ranking por melhor nota, não por média.** Em festa a pessoa canta uma vez bem
e três vezes de brincadeira. A média pune quem se divertiu.

**Nomes de cantor são normalizados.** Sem isso, "João", "joao" e "JOAO " viram
três pessoas no ranking, o que acontece na primeira meia hora de festa.

**`content_hash` pega reimportação, `acoustid` pega formato diferente.** O hash
é do PCM canônico, então o mesmo arquivo importado duas vezes colapsa. Mas o
PCM de um MP3 e de um FLAC da mesma faixa não é igual, e esse caso só o
fingerprint acústico resolve.

**Fingerprint degrada graciosamente.** Sem fpcalc instalado ou sem rede, a
ingestão segue com tags e nome do arquivo. Identificação melhora o catálogo,
não é requisito para cantar. E match fraco do AcoustID não sobrescreve metadado
bom, porque trocar tag correta por palpite irrita mais do que ajuda.

**Fonte quebrada não derruba a busca.** Jamendo fora do ar não pode impedir
alguém de achar o que já está na biblioteca local.

**YouTube por API local (11/12/2026, decisão do usuário).** `providers/youtube.py`
não fala com o YouTube: chama a
[api-golang-music-download-youtube](https://github.com/marcosoleniuk/api-golang-music-download-youtube)
rodando na mesma máquina (`/search`, `/convert?format=mp3`, `/download/...`).
A chave do Google fica só nessa API (variável `API_KEY_YOUTUBE`); o karaokê
guarda apenas o endereço, em Configurações > Músicas (`youtube_api` no
settings.json) ou `api.py --youtube URL`. Sem endereço, a fonte não busca. A
API não informa licença: todo resultado sai com `may_fetch=True` e licença
`"YouTube (licenca nao verificada, uso pessoal)"`, por escolha explícita do
usuário. O áudio é MP3 recomprimido, pior para o Demucs que o FLAC do Jamendo.
Cada busca custa cerca de 100 unidades mais 1 por resultado da cota gratuita
de 10.000/dia; por isso o limite de 15 resultados.

**A normalização avisa sobre qualidade da fonte.** MP3 abaixo de 160kbps gera
alerta na importação, porque o Demucs em fonte comprimida deixa resíduo de voz
audível no instrumental, que é o que estraga karaokê. Melhor avisar ali do que
depois da pessoa cantar.

## O que vem depois

1. **Worker** que consome a fila e roda de fato Demucs, CREPE, LRCLIB e banner
2. **FastAPI** expondo catálogo, upload, fila de sessão e ranking
3. **`JamendoProvider`**: escrito, usa `audiodownload_allowed`; falta testar
   com um `client_id` real

**Certificado do archive.org:** o Python 3.13 recusa a cadeia que o
archive.org entrega (raiz antiga do GoDaddy, modo estrito do OpenSSL). O
`net.py` não desliga a verificação: nesse caso repete a requisição pelo
`curl.exe` do Windows, que valida a mesma cadeia pelo repositório do sistema.
4. **Página da festa** servida pelo cliente, com QR e as duas filas

O `_contrib/` para providers de terceiros já está contemplado no registry: basta
soltar um `.py` que exponha `PROVIDER` ou `build(config)`.
