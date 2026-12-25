@echo off
rem Abre o karaoke (o atalho da area de trabalho aponta para ca).
cd /d "%~dp0"
if not exist ".venv-client\Scripts\pythonw.exe" (
  echo O karaoke ainda nao foi instalado. Rode o INSTALAR.bat primeiro.
  pause
  exit /b 1
)
start "" ".venv-client\Scripts\pythonw.exe" "karaoke-client\main.py" --server ""
