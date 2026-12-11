# shared

Código usado pelo servidor, pela fatia vertical (`karaoke-slice`) e pelo cliente
(`karaoke-client`). **Existe uma cópia só destes arquivos.** Nunca copie
`scoring.py` nem `yin.py` para outra pasta.

Quem importa coloca esta pasta no `sys.path` e faz `import yin` /
`from scoring import ...`.

Dependências: numpy e scipy.
