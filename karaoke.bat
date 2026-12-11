@echo off
rem Abre o karaoke neste desktop, com a biblioteca daqui (modo local):
rem pagina dos convidados, fila, ranking, preparo e capas, tudo nesta maquina.
setlocal
cd /d "%~dp0"
if not exist ".venv-client\Scripts\pythonw.exe" (
  echo Nao achei o ambiente do app em %~dp0.venv-client
  pause
  exit /b 1
)
start "" ".venv-client\Scripts\pythonw.exe" "karaoke-client\main.py" --server ""
