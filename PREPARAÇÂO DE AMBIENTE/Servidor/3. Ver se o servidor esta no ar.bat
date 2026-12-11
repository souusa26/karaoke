@echo off
rem Pergunta ao servidor se esta respondendo, pelo endereco do Tailscale
set "TS=C:\Program Files\Tailscale\tailscale.exe"
set "IP=127.0.0.1"
if exist "%TS%" for /f "usebackq delims=" %%i in (`"%TS%" ip -4 2^>nul`) do set "IP=%%i"
echo Testando http://%IP%:8765 ...
powershell -NoProfile -Command "try { $h = Invoke-RestMethod -Uri 'http://%IP%:8765/api/health' -TimeoutSec 6; Write-Output ('Servidor no ar. Preparo de musicas: ' + $(if ($h.prepare) {'sim'} else {'nao'})) } catch { Write-Output 'Servidor NAO respondeu. Rode 1. Ligar servidor.' }"
echo.
pause
