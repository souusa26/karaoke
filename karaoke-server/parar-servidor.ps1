# Desliga o servidor do karaoke (so o processo do api.py).
$procs = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
    Where-Object { $_.CommandLine -like "*karaoke-server*api.py*" }
if (-not $procs) { Write-Output "Servidor nao estava rodando."; exit 0 }
foreach ($p in $procs) { Stop-Process -Id $p.ProcessId -Force; Write-Output "Parado: processo $($p.ProcessId)" }
