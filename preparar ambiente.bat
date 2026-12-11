@echo off
rem Prepara um computador para usar o karaoke fora de casa (notebook):
rem Python, Tailscale, dependencias do app, endereco do servidor e atalho.
rem Pode rodar de novo quantas vezes quiser.
setlocal
cd /d "%~dp0"
title Karaoke - preparar ambiente
set "INST=%~dp0instalar-notebook.ps1"
if not exist "%INST%" set "INST=%~dp0karaoke-setup\instalar-notebook.ps1"
if not exist "%INST%" (
  echo Nao achei o instalar-notebook.ps1 nesta pasta.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%INST%" %*
echo.
pause
