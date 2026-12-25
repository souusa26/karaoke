@echo off
rem Instala o karaoke neste computador (dois cliques). Pode rodar de novo.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1"
echo.
pause
