@echo off
rem Liga o servidor do karaoke neste desktop, sem janela, para o notebook usar
rem de fora de casa pelo Tailscale. Pode clicar de novo: se ja estiver ligado, so avisa.
setlocal
cd /d "%~dp0"
title Karaoke - ligar servidor
if not exist ".venv-client\Scripts\pythonw.exe" (
  echo Nao achei o ambiente do app em %~dp0.venv-client
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0karaoke-server\iniciar-servidor.ps1"
if errorlevel 1 (
  echo.
  echo O servidor nao subiu. Veja o log em %~dp0karaoke-server\logs\api.log
  pause
  exit /b 1
)
set "TS=C:\Program Files\Tailscale\tailscale.exe"
if exist "%TS%" (
  for /f "usebackq delims=" %%i in (`"%TS%" ip -4 2^>nul`) do (
    echo Endereco para o notebook: %%i
    goto :fim
  )
  echo AVISO: o Tailscale nao esta conectado neste desktop. Sem ele o notebook nao chega aqui.
) else (
  echo AVISO: Tailscale nao encontrado neste desktop.
)
:fim
echo.
echo Deixe o desktop ligado e sem suspender enquanto o notebook estiver usando.
echo Esta janela fecha sozinha em 15 segundos.
timeout /t 15 >nul
