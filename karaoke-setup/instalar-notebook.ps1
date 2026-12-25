# Prepara o notebook para usar o karaoke fora de casa, conversando com o
# servidor do desktop pelo Tailscale. Normalmente e chamado pelo arquivo
# "preparar ambiente.bat"; tambem roda direto:
#
#   powershell -ExecutionPolicy Bypass -File .\instalar-notebook.ps1 [-Servidor 100.x.y.z]
#
# O que faz, nesta ordem:
#   1. Python 3.13: usa o que ja existe; se nao houver, oferece instalar pelo winget
#   2. Tailscale: confere; se nao houver, oferece instalar pelo winget
#   3. Ambiente do app (.venv-client) e dependencias (PySide6 e a maior)
#   4. Endereco do servidor (IP do Tailscale do desktop) e teste de conexao
#   5. Atalho "Karaoke" na area de trabalho
#
# Pode rodar de novo quantas vezes quiser: o que ja esta pronto e mantido.

param([string]$Servidor = "")

$ErrorActionPreference = "Stop"
$PADRAO = "100.108.152.23"      # desktop de casa no Tailscale (10/12/2026)

# Funciona tanto na pasta do zip (instalador na raiz) quanto no desktop
# (instalador em karaoke-setup\)
$raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not (Test-Path (Join-Path $raiz "karaoke-client"))) { $raiz = Split-Path -Parent $raiz }
$venv = Join-Path $raiz ".venv-client"
$cliente = Join-Path $raiz "karaoke-client"
if (-not (Test-Path $cliente)) { Write-Output "Nao achei a pasta karaoke-client ao lado deste instalador."; exit 1 }

function Ask-YesNo([string]$q) {
    $r = Read-Host "$q [S/n]"
    return ($r -eq "" -or $r -match "^[sSyY]")
}
function Test-Winget { return [bool](Get-Command winget -ErrorAction SilentlyContinue) }

# ---- 1. Python ---------------------------------------------------------------
Write-Output "[1/5] Python"
function Find-Python {
    foreach ($c in @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"),
        "C:\Program Files\Python313\python.exe")) {
        if (Test-Path $c) { return $c }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*WindowsApps*") {     # WindowsApps = atalho da Loja, nao e Python
        $v = & $cmd.Source -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($v -and [version]$v -ge [version]"3.11") { return $cmd.Source }
    }
    $pyl = Get-Command py -ErrorAction SilentlyContinue
    if ($pyl) {
        $p = & py -3.13 -c "import sys; print(sys.executable)" 2>$null
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}
$python = Find-Python
if (-not $python) {
    Write-Output "      Python 3.13 nao encontrado."
    if ((Test-Winget) -and (Ask-YesNo "      Instalar o Python 3.13 agora pelo winget?")) {
        winget install --id Python.Python.3.13 -e --scope user --accept-package-agreements --accept-source-agreements
        $python = Find-Python
    }
    if (-not $python) {
        Write-Output "      Instale o Python 3.13 em python.org (marque 'Add python.exe to PATH') e rode de novo."
        exit 1
    }
}
Write-Output "      $python"

# ---- 2. Tailscale --------------------------------------------------------------
Write-Output "[2/5] Tailscale"
$ts = "C:\Program Files\Tailscale\tailscale.exe"
if (-not (Test-Path $ts)) {
    $c = Get-Command tailscale -ErrorAction SilentlyContinue
    if ($c) { $ts = $c.Source }
}
if (-not (Test-Path $ts)) {
    Write-Output "      Tailscale nao encontrado."
    if ((Test-Winget) -and (Ask-YesNo "      Instalar o Tailscale agora pelo winget?")) {
        winget install --id Tailscale.Tailscale -e --accept-package-agreements --accept-source-agreements
    }
    $ts = "C:\Program Files\Tailscale\tailscale.exe"
    if (-not (Test-Path $ts)) {
        Write-Output "      Sem Tailscale o notebook nao alcanca o desktop. Instale em tailscale.com e rode de novo."
        exit 1
    }
}
$meuIp = $null
try { $meuIp = (& $ts ip -4 2>$null | Select-Object -First 1) } catch { }
if ($meuIp) { Write-Output "      conectado; este notebook e $meuIp" }
else {
    Write-Output "      Tailscale instalado, mas nao conectado. Abra o Tailscale (icone perto do relogio),"
    Write-Output "      entre na MESMA conta do desktop e depois continue."
    Read-Host "      Aperte Enter quando estiver conectado"
}

# ---- 3. ambiente e dependencias -------------------------------------------------
Write-Output "[3/5] Ambiente do app em $venv"
if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) { & $python -m venv $venv }
$py = Join-Path $venv "Scripts\python.exe"
Write-Output "      Dependencias (PySide6 e a maior, alguns minutos na primeira vez)"
& $py -m pip install --upgrade pip --quiet
# As versoes testadas no desktop: reinstalar daqui a meses da o mesmo app de hoje
$testadas = @("PySide6==6.12.1", "numpy==2.5.5", "scipy==1.18.1", "sounddevice==0.5.6", "soundfile==0.14.0", "aiohttp==3.14.5", "qrcode==8.2")
& $py -m pip install --quiet $testadas
if ($LASTEXITCODE -ne 0) {
    Write-Output "      As versoes testadas nao servem neste Python; tentando as mais novas que servem"
    & $py -m pip install --quiet "PySide6==6.12.1" numpy scipy sounddevice soundfile aiohttp qrcode
}
if ($LASTEXITCODE -ne 0) { Write-Output "Falhou instalando as dependencias (mensagem acima)."; exit 1 }

# ---- 4. servidor -------------------------------------------------------------------
if (-not $Servidor) {
    $r = Read-Host "[4/5] IP do desktop no Tailscale (Enter = $PADRAO)"
    $Servidor = if ($r) { $r.Trim() } else { $PADRAO }
} else { Write-Output "[4/5] Servidor $Servidor" }
$addr = if ($Servidor -match ":\d+$") { $Servidor } else { "${Servidor}:8765" }
& $py -c "import sys; sys.path.insert(0, r'$cliente'); from engine.settings_store import SettingsStore; SettingsStore().set_last(server='$addr')"
try {
    $r = Invoke-RestMethod -Uri "http://$addr/api/health" -TimeoutSec 6
    Write-Output "      Servidor respondeu: $($r.songs) musicas."
} catch {
    Write-Output "      AVISO: o servidor nao respondeu agora ($($_.Exception.Message))."
    Write-Output "      Confira: Tailscale ligado nas duas maquinas e 'ligar servidor' rodado no desktop."
    Write-Output "      A instalacao continua; o app conecta quando o servidor responder."
}

# ---- 5. atalho -----------------------------------------------------------------------
Write-Output "[5/5] Atalho na area de trabalho"
$bat = Join-Path $raiz "karaoke_ext.bat"
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Karaoke.lnk"
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
if (Test-Path $bat) {
    $s.TargetPath = $bat
    $s.WindowStyle = 7          # minimizado: a janela preta quase nao aparece
} else {
    $s.TargetPath = Join-Path $venv "Scripts\pythonw.exe"
    $s.Arguments = "`"$(Join-Path $cliente 'main.py')`""
}
$s.WorkingDirectory = $raiz
$s.IconLocation = (Join-Path $venv "Scripts\pythonw.exe") + ",0"
$s.Save()
Write-Output ""
Write-Output "Pronto. Abra pelo 'karaoke_ext' desta pasta ou pelo atalho 'Karaoke' na area de trabalho."
Write-Output "Primeira coisa no notebook: a tela 'Teste de mic' (microfone e fone sao desta maquina)."
