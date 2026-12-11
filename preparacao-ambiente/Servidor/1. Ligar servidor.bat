@echo off
rem Atalho: liga o servidor do karaoke que fica em E:\karaoke
if not exist "E:\karaoke\ligar servidor.bat" (
  echo Nao achei E:\karaoke\ligar servidor.bat
  pause
  exit /b 1
)
call "E:\karaoke\ligar servidor.bat"
