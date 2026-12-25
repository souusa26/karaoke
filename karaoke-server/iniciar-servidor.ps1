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

# Sobe a API do YouTube (E:\karaoke\API\api.exe) na porta 8090, se existir e nao
# estiver ouvindo ainda. Nao aborta o servidor principal se ela faltar.
$ytDir = Join-Path $raiz "API"
$ytExe = Join-Path $ytDir "api.exe"
$ytPorta = 8090
$ytNoAr = [bool](Get-NetTCPConnection -State Listen -LocalPort $ytPorta -ErrorAction SilentlyContinue)
if (-not $ytNoAr -and (Test-Path $ytExe)) {
    $env:PORT = "$ytPorta"
    if (-not $env:CORS_ORIGIN) { $env:CORS_ORIGIN = "*" }
    if (-not $env:API_KEY_YOUTUBE) {
        $k = [Environment]::GetEnvironmentVariable("API_KEY_YOUTUBE", "User")
        if ($k) { $env:API_KEY_YOUTUBE = $k }
    }
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
    Start-Process -FilePath $ytExe -WorkingDirectory $ytDir -WindowStyle Hidden
    for ($j = 0; $j -lt 10; $j++) {
        Start-Sleep -Milliseconds 300
        if (Get-NetTCPConnection -State Listen -LocalPort $ytPorta -ErrorAction SilentlyContinue) {
            $ytNoAr = $true
            break
        }
    }
    if ($ytNoAr) { Write-Output "API do YouTube no ar (porta $ytPorta)." }
    else { Write-Output "AVISO: API do YouTube nao respondeu na porta $ytPorta." }
} elseif ($ytNoAr) {
    Write-Output "API do YouTube ja estava no ar (porta $ytPorta)."
}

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
