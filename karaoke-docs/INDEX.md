# Documentação do projeto de karaokê

Sete documentos, com papéis distintos e sem redundância entre eles.

| Arquivo | Para quem | Responde |
|---|---|---|
| **PROJETO.md** | Memória do projeto | O que o software é, por que cada decisão foi tomada, o que existe e o que não existe |
| **AGENTE.md** | Modelo de IA que vá continuar o trabalho | Como mexer no código sem quebrar o que funciona |
| **MANUAL.md** | Usuário | Como instalar e usar, passo a passo |
| **TECNICO.md** | Quem for modificar o código | Cada módulo, cada fórmula, cada campo do banco, cada constante |
| **FRONTEND.md** | Quem for construir o cliente | Stack, design system, arquitetura de tempo real e ordem das telas |
| **NOVA-FONTE-DE-MUSICA.md** | Você, ao pedir a um agente uma nova fonte de busca e download | O que conferir na API, passo a passo e o prompt pronto |
| **AVALIACAO-2026-12-22.md** | Você, antes da próxima festa | Como o app se sai entre amigos: notas por área, o que já foi ajustado e o que falta |

## Por onde começar

**Se você é o usuário e quer usar:** `MANUAL.md`, Parte 1.

**Se você quer lembrar em que pé está o projeto:** `PROJETO.md`, seções 6
(estado atual), 8 (ordem de trabalho e roadmap, com os pedidos do usuário em
8.1) e 9 (pendências).

**Se você é um modelo retomando o trabalho:** `AGENTE.md` inteiro primeiro,
depois `PROJETO.md`, depois `TECNICO.md` conforme a necessidade. Não comece a
escrever código tendo lido só o primeiro.

**Se você precisa entender um módulo específico:** `TECNICO.md`, seção
correspondente.

## Pacotes de código

| Pacote | Conteúdo | Estado |
|---|---|---|
| `karaoke-slice` | Scoring, detector de altura, preparo e execução de uma música | Validado. 13 verificações sobre 15 casos sintéticos |
| `karaoke-server` | Banco, fila de jobs, providers, ingestão | Validado. 69 verificações |
| `karaoke-client` | Cliente PySide6/QML: todas as telas, fila e página dos convidados | Fases 1 a 8 (4 a 8 em modo local, sem API do servidor), capas, papel de parede, busca na internet, dupla com dois microfones, remoção e renomear com PIN, modo servidor pelo Tailscale, foto dos convidados e prévia na biblioteca, ranking no celular, letra completa (transcrição dos trechos sem letra e editor), voz no fone com eco e afinador, níveis de dificuldade. Correções e ajustes para a festa, feedback pelo celular, ordem das músicas e correções da festa simulada, de 22 e 23/12/2026, no fim do README dele. 341 verificações |
| `shared` | `scoring.py` e `yin.py`, cópia única usada por todos | Movidos da `karaoke-slice` em 10/12/2026 |

Arquivos de clicar em `E:\karaoke`: **karaoke** (abre o app no desktop, modo
local), **ligar servidor** (servidor para o notebook), **preparar ambiente** e
**karaoke_ext** (os dois do notebook, também dentro do zip).

Para levar o karaokê para fora de casa (desktop como servidor, notebook pelo
Tailscale): `E:\karaoke\Tutorial instalação fora da rede.html`, que também vai
dentro de `dist\karaoke-notebook.zip`.

Cada pacote tem seu próprio README com instruções de instalação e as decisões
específicas daquela camada.

## A pendência que bloqueia o resto

O sistema de pontuação **nunca foi calibrado com voz humana real**. Os pesos
estão em valores plausíveis, não medidos. Até que isso seja feito, qualquer
trabalho em cima do scoring é construção sobre suposição. O histórico já tem 24
músicas cantadas de verdade (metade ou mais da letra, contadas em 22/12/2026),
um ponto de partida para comparar a nota com a opinião de quem ouviu.

O caminho é rodar `prepare.py` numa música e cantar com `sing.py`. O que importa
não é o número absoluto, é se a ordem bate com a percepção: cantar bem precisa
dar mais que cantar mal, e cantar mal de jeitos diferentes precisa cair nas
dimensões certas.
