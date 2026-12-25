# Prompt: busca de músicas novas na página do celular (QR code)

Para colar no Antigravity (ou outro agente), com a pasta `E:\karaoke` aberta.
Antes, peça para ele criar um branch git novo. Depois, rode os testes:

```powershell
cd E:\karaoke\karaoke-client; ..\.venv-client\Scripts\python.exe test_client.py
```

**O que este prompt pede:** o convidado busca uma música que não está na
biblioteca e faz um pedido. Você aprova (ou recusa) no app, e só então a
música é baixada, preparada e entra na fila em nome de quem pediu.

**O que ele deixa de fora de propósito:** fonte sem licença declarada (hoje, o
YouTube) não aparece para os convidados. Para essas músicas, o convidado manda
um pedido por nome e você decide de onde trazer o arquivo.

## O prompt

```text
Contexto: app de karaokê em Python (PySide6/QML). Os convidados entram por uma
página no celular (QR code), servida por karaoke-client/engine/guest_server.py
(aiohttp) com a interface em karaoke-client/web/index.html. Hoje essa página
só busca na biblioteca já preparada. Quero que o convidado também possa pedir
músicas que ainda não estão na biblioteca.

Leia antes de escrever código:
1. karaoke-docs/AGENTE.md (regras do projeto, obrigatório)
2. karaoke-docs/PROJETO.md, seções 5.3 (página da festa) e 5.4 (fontes)
3. karaoke-client/engine/guest_server.py e karaoke-client/web/index.html
4. karaoke-client/engine/downloader.py e karaoke-server/providers/base.py
   (Candidate: license, may_fetch)
5. Em karaoke-client/bridges/app_bridge.py: remoteSearch, download, a fila
   (enqueue) e como o preparo termina e registra a música (self.prep.jobs)
6. karaoke-client/engine/library.py (enqueue e o limite de pedidos por
   convidado)

O que fazer:
1. Rota GET /api/search?q=... no guest_server (mesma verificação do código da
   festa das outras rotas). Usa o Downloader do app e devolve SÓ os
   resultados com licença declarada: Candidate.license diferente de
   "unknown" e may_fetch verdadeiro. Resultado sem licença declarada não
   aparece para o convidado em hipótese nenhuma. Limite de 10 resultados e no
   máximo 1 busca a cada 3 segundos por convidado.
2. Rota POST /api/request {key | texto livre}: cria um PEDIDO, não baixa nada.
   Dois tipos: (a) um resultado da busca (key); (b) "não achei": título e
   artista digitados pelo convidado. Limite de 2 pedidos pendentes por
   convidado. Pedidos ficam no banco local (tabela nova, criada com o mesmo
   padrão de migração de karaoke-server/db.py), com nome do convidado, hora e
   estado: pendente, aprovado, recusado, baixando, preparando, pronto, erro.
3. No app (QML), na tela Fila e QR: lista "Pedidos de músicas novas" com
   Aprovar e Recusar. Aprovar um pedido do tipo (a) chama o mesmo caminho do
   botão de download da biblioteca (download -> preparo). Quando o preparo
   terminar e a música entrar na biblioteca, ela entra na fila em nome de quem
   pediu. Pedido do tipo (b) só mostra o texto: quem decide de onde trazer o
   arquivo sou eu; ao aprovar, ele vira um lembrete marcado como "aguardando
   arquivo".
4. Na página do celular (web/index.html), aba Buscar: quando a busca na
   biblioteca não achar nada (ou num botão "Não achou? Buscar na internet"),
   mostra os resultados da rota nova, cada um com "Pedir esta" e o aviso de
   que precisa da aprovação do anfitrião e leva alguns minutos para ficar
   pronta. Abaixo, "Não achei: pedir pelo nome" (título e artista). Em "Minha
   fila", o convidado vê o estado dos pedidos dele.
5. No modo servidor (notebook pelo Tailscale), a busca e o download acontecem
   no desktop, como no botão da biblioteca hoje (engine/server_client.py).
   Mantenha os dois modos funcionando.
6. Nada de chave, senha ou endereço de API na página do celular nem nas
   respostas das rotas.
7. Testes em karaoke-client/test_client.py, sem internet (Downloader com
   fonte falsa): resultado sem licença não aparece; limite de pedidos;
   aprovar leva ao download; recusar não baixa; pedido por nome não baixa
   nada. Rode o arquivo inteiro e me mostre o resultado; todos os testes que
   já existiam também precisam passar.
8. Documentação: README do karaoke-client e a seção 5.3 do PROJETO.md.

Regras:
- Responda em português do Brasil.
- Branch git novo; não faça push.
- Não mexa em .gitignore, settings.json, pin-padrao.json, musicas/, pacotes/
  nem data/.
- Se algo não estiver claro, pergunte em vez de supor.
- No fim, diga o que mudou arquivo por arquivo, o que testou e o que não
  conseguiu testar.
```

## Depois

Abra o app, leia o QR com o celular e teste: buscar, pedir, aprovar no app e
ver a música entrar na fila com o nome de quem pediu.
