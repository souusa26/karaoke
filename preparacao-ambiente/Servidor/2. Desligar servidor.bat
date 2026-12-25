@echo off
rem Atalho: desliga o servidor do karaoke (api.py) e a API do YouTube (api.exe)
powershell -NoProfile -ExecutionPolicy Bypass -File "E:\karaoke\karaoke-server\parar-servidor.ps1"
echo.
pause
