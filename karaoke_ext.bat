@echo off
rem Abre o karaoke em ambiente externo (notebook fora de casa), usando a
rem biblioteca do desktop pelo Tailscale. Rode "preparar ambiente" antes, uma vez.
setlocal
cd /d "%~dp0"
title Karaoke externo
set "PY=.venv-client\Scripts\python.exe"
set "PYW=.venv-client\Scripts\pythonw.exe"
if not exist "%PYW%" (
  echo O ambiente ainda nao foi preparado. Rode "preparar ambiente" primeiro.
  pause
  exit /b 1
)
rem endereco salvo pelo "preparar ambiente"; sem ele, o desktop de casa
set "SRV="
for /f "usebackq delims=" %%i in (`%PY% -c "import sys; sys.path.insert(0, r'karaoke-client'); from engine.settings_store import SettingsStore; print(SettingsStore().last('server', '') or '')"`) do set "SRV=%%i"
if "%SRV%"=="" set "SRV=100.108.152.23:8765"
powershell -NoProfile -Command "try { Invoke-RestMethod -Uri 'http://%SRV%/api/health' -TimeoutSec 6 | Out-Null; exit 0 } catch { exit 1 }"
if errorlevel 1 (
  echo.
  echo O servidor do desktop ^(%SRV%^) nao respondeu.
  echo Confira: Tailscale ligado neste computador e no desktop, desktop acordado
  echo e "ligar servidor" rodado la.
  echo.
  choice /c AS /n /m "[A] abrir assim mesmo   [S] sair: "
  if errorlevel 2 exit /b 1
)
start "" "%PYW%" "karaoke-client\main.py" --server "%SRV%"
