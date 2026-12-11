@echo off
rem Atalho: desliga o servidor do karaoke (so o processo do api.py)
powershell -NoProfile -ExecutionPolicy Bypass -File "E:\karaoke\karaoke-server\parar-servidor.ps1"
echo.
pause
