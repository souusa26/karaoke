# Instala o karaoke neste computador. Normalmente e chamado pelo
# "INSTALAR.bat" (dois cliques). Tambem roda direto:
#
#   powershell -ExecutionPolicy Bypass -File .\instalar.ps1
#
# O que faz, nesta ordem (sem pedir administrador):
#   1. Python 3.13: usa o que ja existe; se nao houver, instala pelo winget
#   2. ffmpeg (le e converte os arquivos de musica): idem
#   3. Ambiente do app (.venv-client): janela, pagina dos convidados, microfone
#   4. Placa de video: com NVIDIA o preparo usa a placa; sem ela, o processador
#   5. Ambiente do preparo de musicas (.venv-server): separa voz, notas e letra
#   6. Conferencia rapida do que foi instalado
#   7. PIN (trava para apagar musica e zerar ranking)
#   8. Atalho "Karaoke" na area de trabalho
#
# Pode rodar de novo quantas vezes quiser: o que ja esta pronto e mantido.

$ErrorActionPreference = "Continue"   # erros tratados a mao (PS 5.1 trata stderr de programa como erro)
$raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
$cliente = Join-Path $raiz "karaoke-client"
$vApp = Join-Path $raiz ".venv-client"
$vPrep = Join-Path $raiz ".venv-server"
if (-not (Test-Path $cliente)) { Write-Host "Nao achei a pasta karaoke-client ao lado deste instalador. Descompacte o zip inteiro e rode de novo."; exit 1 }

function Ask-YesNo([string]$q) {
    $r = Read-Host "$q [S/n]"
    return ($r -eq "" -or $r -match "^[sSyY]")
}
function Test-Winget { return [bool](Get-Command winget -ErrorAction SilentlyContinue) }
function Update-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Step([string]$t) { Write-Host ""; Write-Host $t -ForegroundColor Magenta }
function Ok([string]$t) { Write-Host "      $t" -ForegroundColor Green }
function Info([string]$t) { Write-Host "      $t" }
function Fail([string]$t) {
    Write-Host ""; Write-Host "      $t" -ForegroundColor Red
    Write-Host "      Pode rodar o INSTALAR.bat de novo depois de resolver: o que ja foi feito e mantido."
    exit 1
}
function Pip([string]$py, [string[]]$pipArgs) {
    & $py -m pip @pipArgs | Out-Host
    if ($LASTEXITCODE -ne 0) { return $false }
    return $true
}

Write-Host "==================================================================="
Write-Host " KARAOKE - instalacao"
Write-Host " pasta: $raiz"
Write-Host " Leva de 20 a 40 minutos na primeira vez e baixa uns 3 a 4 GB."
Write-Host "==================================================================="

# ---- 1. Python ---------------------------------------------------------------
Step "[1/8] Python"
function Find-Python {
    foreach ($c in @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"),
        "C:\Program Files\Python313\python.exe")) {
        if (Test-Path $c) { return $c }
    }
    $pyl = Get-Command py -ErrorAction SilentlyContinue
    if ($pyl) {
        $p = & py -3.13 -c "import sys; print(sys.executable)" 2>$null
        if ($p -and (Test-Path $p)) { return $p }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*WindowsApps*") {     # WindowsApps = atalho da Loja, nao e Python
        $v = & $cmd.Source -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($v -eq "3.13") { return $cmd.Source }
    }
    return $null
}
$python = Find-Python
if (-not $python) {
    Info "Python 3.13 nao encontrado."
    if (-not (Test-Winget)) { Fail "Instale o Python 3.13 em https://www.python.org/downloads/ (marque 'Add python.exe to PATH') e rode de novo." }
    if (-not (Ask-YesNo "      Instalar o Python 3.13 agora?")) { Fail "Sem Python nao da para seguir." }
    winget install --id Python.Python.3.13 -e --scope user --accept-package-agreements --accept-source-agreements
    Update-Path
    $python = Find-Python
    if (-not $python) { Fail "O Python foi instalado, mas nao achei o python.exe. Feche esta janela e rode o INSTALAR.bat de novo." }
}
Ok "usando $python"

# ---- 2. ffmpeg -----------------------------------------------------------------
Step "[2/8] ffmpeg (le os arquivos de musica)"
Update-Path
if (Get-Command ffmpeg -ErrorAction SilentlyContinue) {
    Ok "ja instalado"
} else {
    if (-not (Test-Winget)) { Fail "Instale o ffmpeg (https://www.gyan.dev/ffmpeg/builds/) e coloque a pasta bin no PATH." }
    winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements
    Update-Path
    if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
        $f = Get-ChildItem (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Packages") -Recurse -Filter ffmpeg.exe -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($f) { $env:Path += ";" + $f.DirectoryName; Ok "instalado em $($f.DirectoryName)" }
        else { Fail "O ffmpeg nao apareceu depois de instalar. Feche esta janela e rode o INSTALAR.bat de novo." }
    } else { Ok "instalado" }
}

# ---- 3. app ----------------------------------------------------------------------
Step "[3/8] App do karaoke (janela, pagina dos convidados, microfone)"
$pyApp = Join-Path $vApp "Scripts\python.exe"
if (-not (Test-Path $pyApp)) { & $python -m venv $vApp; if ($LASTEXITCODE -ne 0) { Fail "Nao consegui criar o ambiente do app." } }
Pip $pyApp @("install", "--upgrade", "pip", "--quiet") | Out-Null
if (-not (Pip $pyApp @("install", "--quiet", "-r", (Join-Path $raiz "requisitos-app.txt")))) { Fail "A instalacao do app falhou (mensagem acima). Confira a internet e rode de novo." }
Ok "pronto"

# ---- 4. placa de video -----------------------------------------------------------
Step "[4/8] Placa de video"
$nvidia = $false
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) {
    $nome = (& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1)
    if ($LASTEXITCODE -eq 0 -and $nome) { $nvidia = $true; Ok "NVIDIA encontrada ($nome): o preparo usa a placa (rapido)" }
}
if (-not $nvidia) {
    Info "Sem placa NVIDIA: o preparo de musicas vai usar o processador."
    Info "Funciona, mas cada musica pode levar de 10 a 30 minutos para ficar pronta."
}
$index = if ($nvidia) { "https://download.pytorch.org/whl/cu126" } else { "https://download.pytorch.org/whl/cpu" }

# ---- 5. preparo de musicas -------------------------------------------------------
Step "[5/8] Preparo de musicas (download grande, pode demorar)"
$pyPrep = Join-Path $vPrep "Scripts\python.exe"
if (-not (Test-Path $pyPrep)) { & $python -m venv $vPrep; if ($LASTEXITCODE -ne 0) { Fail "Nao consegui criar o ambiente do preparo." } }
Pip $pyPrep @("install", "--upgrade", "pip", "--quiet") | Out-Null
$temTorch = (& $pyPrep -c "import torch, torchaudio; print('ok')" 2>$null) -eq "ok"
if ($temTorch) {
    Ok "PyTorch ja instalado"
} else {
    Info "PyTorch ($(if ($nvidia) {'versao para placa NVIDIA, uns 2,5 GB'} else {'versao para processador, uns 300 MB'}))"
    if (-not (Pip $pyPrep @("install", "torch==2.14.1", "torchaudio==2.11.0", "--index-url", $index))) {
        Info "Essa versao nao esta disponivel; tentando a mais recente do mesmo tipo."
        if (-not (Pip $pyPrep @("install", "torch", "torchaudio", "--index-url", $index))) { Fail "A instalacao do PyTorch falhou (mensagem acima)." }
    }
}
if (-not (Pip $pyPrep @("install", "--quiet", "-r", (Join-Path $raiz "requisitos-preparo.txt")))) { Fail "A instalacao do preparo falhou (mensagem acima). Confira a internet e rode de novo." }
Ok "pronto"

# ---- 6. conferencia --------------------------------------------------------------
Step "[6/8] Conferindo"
$r = & $pyApp -c "import PySide6, aiohttp, sounddevice, soundfile, scipy, qrcode; import sounddevice as sd; print(len([d for d in sd.query_devices() if d['max_input_channels'] > 0]))" 2>&1
if ($LASTEXITCODE -ne 0) { Fail "O app nao abriu as bibliotecas: $r" }
Ok "app ok ($r entrada(s) de audio, como microfones, encontradas)"
$r = & $pyPrep -c "import torch, demucs, torchcrepe, faster_whisper, librosa; print('placa de video' if torch.cuda.is_available() else 'processador')" 2>&1
if ($LASTEXITCODE -ne 0) { Fail "O preparo nao abriu as bibliotecas: $r" }
Ok "preparo ok (vai usar: $r)"
if ($nvidia -and $r -notlike "*placa*") { Info "Aviso: tem NVIDIA mas o PyTorch nao enxergou a placa. Atualize o driver da NVIDIA; ate la o preparo usa o processador." }

# ---- 7. PIN ------------------------------------------------------------------------
Step "[7/8] PIN"
$pinFile = Join-Path $cliente "pin-padrao.json"
if (Test-Path $pinFile) {
    Ok "ja definido (para trocar: Configuracoes > Musicas, no app)"
} else {
    Info "O PIN trava o que um convidado nao deve fazer: apagar musica, renomear e zerar o ranking."
    $pinPy = @'
import getpass, json, secrets, sys
sys.path.insert(0, sys.argv[1])
from engine.pin import _digest
while True:
    a = getpass.getpass("      Crie um PIN de 4 a 8 numeros (nao aparece ao digitar): ").strip()
    if not (4 <= len(a) <= 8 and a.isdigit()):
        print("      Precisa ter de 4 a 8 numeros."); continue
    if getpass.getpass("      Digite de novo: ").strip() != a:
        print("      Os dois nao bateram. De novo."); continue
    break
salt = secrets.token_hex(8)
open(sys.argv[2], "w", encoding="utf-8").write(json.dumps({"salt": salt, "hash": _digest(a, salt)}))
print("      PIN criado.")
'@
    $tmp = Join-Path $env:TEMP "karaoke-pin.py"
    Set-Content -Path $tmp -Value $pinPy -Encoding UTF8
    & $pyApp $tmp $cliente $pinFile
    Remove-Item $tmp -ErrorAction SilentlyContinue
    if (-not (Test-Path $pinFile)) { Info "PIN nao criado agora; o app pede para criar quando precisar (Configuracoes > Musicas)." }
}

# ---- 8. atalho ---------------------------------------------------------------------
Step "[8/8] Atalho na area de trabalho"
foreach ($d in @("musicas", "pacotes")) { New-Item -ItemType Directory -Force -Path (Join-Path $raiz $d) | Out-Null }
$bat = Get-Item (Join-Path $raiz "Abrir Karaoke.bat")
$desk = [Environment]::GetFolderPath("Desktop")
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut((Join-Path $desk "Karaoke.lnk"))
$lnk.TargetPath = $bat.FullName
$lnk.WorkingDirectory = $raiz
$lnk.WindowStyle = 7
$lnk.Description = "Abrir o karaoke"
$lnk.Save()
Ok "criado: Karaoke"

Write-Host ""
Write-Host "===================================================================" -ForegroundColor Green
Write-Host " PRONTO! Abra pelo atalho 'Karaoke' na area de trabalho." -ForegroundColor Green
Write-Host ""
Write-Host " Para colocar musicas: arraste arquivos de audio (mp3, flac...) para a"
Write-Host " janela do app, ou copie para a pasta 'musicas' e clique em Atualizar"
Write-Host " biblioteca. Na primeira musica o app baixa os modelos (uns minutos a mais)."
Write-Host ""
Write-Host " Na primeira vez que abrir, o Windows pode perguntar se libera a rede:"
Write-Host " libere em 'Redes privadas' para os celulares acessarem o QR."
Write-Host "==================================================================="
