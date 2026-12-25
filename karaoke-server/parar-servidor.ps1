# Desliga o servidor do karaoke (api.py) e a API do YouTube (api.exe).
# Acha pelo comando (api.py) e tambem por quem ouve a porta do servidor: quando o
# servidor foi aberto como administrador, o Windows esconde o comando dele de um
# PowerShell comum e so a porta revela o processo.
param([int]$Porta = 8765, [int]$PortaYouTube = 8090)

$ids = @()
$ids += Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*karaoke-server*api.py*" } | ForEach-Object { $_.ProcessId }
$ids += Get-NetTCPConnection -State Listen -LocalPort $Porta -ErrorAction SilentlyContinue |
    ForEach-Object { $_.OwningProcess } |
    Where-Object { (Get-Process -Id $_ -ErrorAction SilentlyContinue).ProcessName -match '^pythonw?$' }
$ids += Get-CimInstance Win32_Process -Filter "Name='api.exe'" |
    Where-Object { $_.ExecutablePath -like "*karaoke*API*api.exe" } | ForEach-Object { $_.ProcessId }
$ids += Get-NetTCPConnection -State Listen -LocalPort $PortaYouTube -ErrorAction SilentlyContinue |
    ForEach-Object { $_.OwningProcess } |
    Where-Object { (Get-Process -Id $_ -ErrorAction SilentlyContinue).ProcessName -eq 'api' }
$ids = $ids | Sort-Object -Unique

if (-not $ids) { Write-Output "Servidor nao estava rodando."; exit 0 }
$falhou = $false
foreach ($id in $ids) {
    try { Stop-Process -Id $id -Force -ErrorAction Stop; Write-Output "Parado: processo $id" }
    catch { $falhou = $true; Write-Output "Nao consegui parar o processo $id (acesso negado)." }
}
if ($falhou) {
    Write-Output ""
    Write-Output "O servidor foi aberto como administrador. Clique com o botao direito em"
    Write-Output "'2. Desligar servidor.bat' e escolha 'Executar como administrador'."
    exit 1
}
