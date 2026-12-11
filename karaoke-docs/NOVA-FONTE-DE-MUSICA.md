# Como pedir a um agente (Antigravity ou outro) para ligar uma nova fonte de música

Este guia serve para quando você achar uma API que busca e baixa músicas e
quiser que ela apareça em **Biblioteca > Buscar na internet**, junto com o
Internet Archive e o Jamendo.

## Antes de pedir: confira a API (5 minutos)

Responda estas perguntas olhando a documentação da API. Se alguma resposta for
"não sei", descubra antes. É o que o agente mais erra quando adivinha.

1. **Quem mantém?** Empresa ou projeto conhecido, com documentação pública. Um
   repositório pessoal sem manutenção recente quebra sem aviso.
2. **A licença permite baixar?** A API precisa dizer, música por música, se o
   download é autorizado (como o Jamendo faz com `audiodownload_allowed`). O
   projeto decidiu não usar fontes sem licença (PROJETO.md, seção 5.4). Isso
   deixa de fora, por exemplo, baixadores de YouTube.
3. **Precisa de chave?** Se precisar, crie a chave no site da API e guarde.
   **Não cole a chave no prompt nem no código.** Ela entra depois pelo app, em
   Configurações > Músicas.
4. **Qual formato de áudio entrega?** FLAC ou WAV é o ideal; MP3 de 256 kbps ou
   mais serve. Abaixo disso, a separação de voz piora.
5. **Tem limite de pedidos?** Anote o número (por minuto ou por dia).
6. **Onde está a documentação?** Copie o endereço: ele vai no prompt.

## Passo a passo

1. Abra a pasta `E:\karaoke` no Antigravity.
2. Peça para ele criar um branch no git antes de mexer. Se algo der errado, o
   código anterior continua intacto.
3. Cole o prompt abaixo, trocando o que está entre `<...>` pelas respostas da
   lista acima.
4. Quando ele terminar, rode os testes (ele também deve rodar):
   ```powershell
   cd E:\karaoke\karaoke-client; ..\.venv-client\Scripts\python.exe test_client.py
   ```
   ```powershell
   cd E:\karaoke\karaoke-server; ..\.venv-server\Scripts\python.exe test_server.py
   ```
   Os dois precisam terminar sem nenhuma falha (o do cliente mostra "TUDO OK").
5. Abra o app (`karaoke.bat`), vá em Configurações > Músicas, cole a chave (se
   houver) e teste em Biblioteca > Buscar na internet: busque uma música,
   baixe e veja se ela é preparada sozinha.
6. Se funcionou, peça para ele fazer o commit no branch. Junte ao `main` só
   depois de usar numa festa sem problema.

## O prompt

Copie tudo dentro do bloco:

```text
Contexto: este é um app de karaokê em Python (PySide6/QML no cliente,
providers de música no servidor). Quero adicionar uma nova fonte de busca e
download de músicas chamada <NOME DA FONTE>.

Documentação da API: <ENDEREÇO DA DOCUMENTAÇÃO>
Precisa de chave: <sim, campo "<nome do parâmetro>" | não>
Formato de áudio entregue: <ex.: FLAC, MP3 320 kbps>
Como a API informa se o download é permitido: <campo ou regra da documentação>
Limite de pedidos: <ex.: 60 por minuto>

Antes de escrever código, leia nesta ordem:
1. karaoke-docs/AGENTE.md (regras do projeto, obrigatório)
2. karaoke-docs/PROJETO.md, seção 5.4 (decisão sobre fontes de música)
3. karaoke-server/providers/base.py (contrato AudioSource e Candidate)
4. karaoke-server/providers/jamendo.py (modelo a seguir: fonte com chave e
   licença por faixa) e karaoke-server/providers/internet_archive.py
5. karaoke-server/providers/registry.py e karaoke-server/providers/net.py
6. karaoke-client/engine/downloader.py e karaoke-client/engine/remote.py
7. Em karaoke-client/bridges/app_bridge.py e
   karaoke-client/qml/screens/SettingsScreen.qml, como a chave do Jamendo é
   guardada e editada

O que fazer:
1. Crie karaoke-server/providers/<nome>.py implementando AudioSource
   (search, resolve, fetch), no mesmo estilo do jamendo.py. Use só a
   biblioteca padrão e o módulo providers/net.py para HTTP. Não instale
   pacotes novos sem me perguntar.
2. Preencha Candidate.license com a licença real de cada faixa e
   Candidate.may_fetch=True só quando a API disser que o download é
   permitido. fetch() deve recusar com NotPermitted quando may_fetch for
   falso. Se a API não informar licença, pare e me diga, não invente.
3. Registre a fonte em BUILTIN (registry.py) e o nome de exibição em
   PROVIDER_LABEL (downloader.py).
4. Se houver chave: ela vem das configurações do app, nunca escrita no
   código, em testes ou em logs. Siga o mesmo caminho do client_id do Jamendo
   (settings.json, campo em Configurações > Músicas, registry() em
   engine/remote.py). Sem chave, a fonte não busca e a tela diz o que falta.
5. Erros da fonte (rede, chave errada, limite de pedidos) viram aviso na
   busca e não derrubam as outras fontes.
6. O arquivo baixado vai para musicas/ com o .source.json (fonte e licença),
   como as fontes atuais, para o preparo automático pegar.
7. Testes: acrescente em karaoke-client/test_client.py e
   karaoke-server/test_server.py casos com respostas falsas da API (sem
   chamar a internet): busca normal, faixa sem permissão recusada, erro de
   rede virando aviso. Rode os dois arquivos de teste e me mostre o
   resultado; todos precisam passar, inclusive os que já existiam.
8. Atualize a documentação: README da karaoke-server, karaoke-docs/TECNICO.md
   (seção dos providers) e a seção 5.4 do PROJETO.md.

Regras:
- Responda em português do Brasil.
- Trabalhe num branch git novo e não faça push.
- Não mexa em .gitignore, settings.json, pin-padrao.json, musicas/,
  pacotes/ nem data/.
- Se a API pedir algo que você não consegue confirmar pela documentação,
  pergunte em vez de supor.
- No fim, me diga o que mudou, arquivo por arquivo, o que testou e o que não
  conseguiu testar.
```

## Depois

- Se a API mudar e a busca começar a dar erro, o app mostra o aviso "<fonte>:
  erro" e as outras fontes continuam funcionando. Peça ao agente para ajustar
  só `providers/<nome>.py`.
- No notebook, a busca passa pelo servidor do desktop. A chave fica salva no
  desktop, não precisa repetir no notebook.
