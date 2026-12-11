# Liga o servidor do karaoke sem janela (pythonw). Se ja estiver no ar, nao
# abre outro. Log em karaoke-server\logs\api.log.
#
#   powershell -ExecutionPolicy Bypass -File E:\karaoke\karaoke-server\iniciar-servidor.ps1

$ErrorActionPreference = "Stop"
$aqui = Split-Path -Parent $MyInvocation.MyCommand.Path
$raiz = Split-Path -Parent $aqui
$pyw = Join-Path $raiz ".venv-client\Scripts\pythonw.exe"
$api = Join-Path $aqui "api.py"
$porta = 8765

try {
    $r = Invoke-RestMethod -Uri "http://127.0.0.1:$porta/api/health" -TimeoutSec 2
    Write-Output "Servidor ja estava no ar ($($r.songs) musicas)."
    exit 0
} catch { }

if (-not (Test-Path $pyw)) { Write-Output "Nao achei $pyw"; exit 1 }
Start-Process -FilePath $pyw -ArgumentList "`"$api`"" -WorkingDirectory $aqui -WindowStyle Hidden

for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $r = Invoke-RestMethod -Uri "http://127.0.0.1:$porta/api/health" -TimeoutSec 2
        Write-Output "Servidor no ar: $($r.songs) musicas. Log: $aqui\logs\api.log"
        exit 0
    } catch { }
}
Write-Output "O servidor nao respondeu em 15 s. Veja $aqui\logs\api.log"
exit 1
