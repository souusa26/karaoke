@echo off
rem Cria a tarefa que liga o servidor ao entrar no Windows e a regra de
rem firewall que libera a porta 8765 so para o Tailscale. Pede administrador.
rem Para desfazer: 5. Desfazer ligar sozinho.bat
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -NoExit -File \"E:\karaoke\karaoke-server\instalar-inicio-automatico.ps1\"'"
