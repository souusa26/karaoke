# Faz o servidor do karaoke ligar sozinho, sem janela, sempre que voce entrar
# no Windows deste desktop. E opcional: sem isto, use iniciar-servidor.ps1.
#
# O que este script muda no Windows (por isso voce roda, nao o app):
#   1. Cria a tarefa agendada "Karaoke Servidor" (so para o seu usuario, sem
#      privilegio de administrador), disparada no logon.
#   2. Se rodar como administrador: cria a regra de firewall "Karaoke Servidor
#      (Tailscale)", liberando a porta 8765 SO para enderecos do Tailscale
#      (100.64.0.0/10). Sem administrador, este passo e pulado e avisado.
#
# Para desfazer:  instalar-inicio-automatico.ps1 -Remover

param([switch]$Remover)

$ErrorActionPreference = "Stop"
$aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$tarefa = "Karaoke Servidor"
$regra = "Karaoke Servidor (Tailscale)"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)

if ($Remover) {
    Unregister-ScheduledTask -TaskName $tarefa -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Tarefa removida."
    if ($admin) { Remove-NetFirewallRule -DisplayName $regra -ErrorAction SilentlyContinue; Write-Output "Regra de firewall removida." }
    else { Write-Output "Para remover a regra de firewall, rode de novo como administrador." }
    exit 0
}

$script = Join-Path $aqui "iniciar-servidor.ps1"
$acao = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$gatilho = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
# atraso de 30 s: o Tailscale precisa subir antes para o servidor achar o IP dele
$gatilho.Delay = "PT30S"
$config = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $tarefa -Action $acao -Trigger $gatilho -Settings $config `
    -Description "Servidor do karaoke (karaoke-server\api.py), sem janela" -Force | Out-Null
Write-Output "Tarefa '$tarefa' criada: o servidor liga 30 s depois do seu logon."

if ($admin) {
    Remove-NetFirewallRule -DisplayName $regra -ErrorAction SilentlyContinue
    New-NetFirewallRule -DisplayName $regra -Direction Inbound -Protocol TCP -LocalPort 8765 `
        -RemoteAddress "100.64.0.0/10" -Action Allow -Profile Any | Out-Null
    Write-Output "Regra de firewall criada: porta 8765 so para o Tailscale."
} else {
    Write-Output "AVISO: sem administrador, a regra de firewall nao foi criada."
    Write-Output "Se o notebook nao conectar, rode este script de novo como administrador."
}
