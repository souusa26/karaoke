@echo off
rem Remove a tarefa e a regra de firewall criadas pelo passo 4. Pede administrador.
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -NoExit -File \"E:\karaoke\karaoke-server\instalar-inicio-automatico.ps1\" -Remover'"
