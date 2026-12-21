# Instala o LuAr Linux em servidores Ubuntu por senha (scp + ssh -t). Quem digita as senhas e o operador.
# Uso: powershell -ExecutionPolicy Bypass -File instalar_remoto.ps1 -pacote C:\caminho\luar-linux-2.2.1.tar.gz -alvos usuario@ip,usuario2@ip2
param([string]$pacote, [string[]]$alvos, [string]$bancoHost = "localhost", [int]$bancoPorta = 5687)
$alvos = @($alvos | ForEach-Object { $_ -split '[,; ]+' } | Where-Object { $_ })  # -File passa 'a,b' como 1 texto
$remoto = "cd /tmp && rm -rf luar-linux-2.2.1 && tar xzf luar-linux-2.2.1.tar.gz && cd luar-linux-2.2.1 && echo; hostname; uname -m; python3 --version; grep PRETTY /etc/os-release; (timeout 5 bash -c '</dev/tcp/$bancoHost/$bancoPorta' && echo BANCO_OK) || { echo 'BANCO_FALHA: este servidor nao alcanca ${bancoHost}:$bancoPorta - instalacao cancelada'; exit 1; }; echo; sudo bash instalar.sh; echo; echo '--- status final'; systemctl is-active luar; systemctl is-enabled luar"
foreach ($alvo in $alvos) {
    $u = $alvo.Split('@')[0]
    Write-Host ""
    Write-Host "==================================================================" -ForegroundColor Cyan
    Write-Host "=== LuAr 2.2.1: instalando em $alvo" -ForegroundColor Cyan
    Write-Host "Senha do '$u' sera pedida 3 vezes: envio, login e sudo." -ForegroundColor Yellow
    Write-Host "Instalador: Enter nos padroes do banco + senha do postgres; internet: S; unidade do servidor." -ForegroundColor Yellow
    Write-Host ">>> 1/2 enviando o pacote" -ForegroundColor Cyan
    scp -o PubkeyAuthentication=no -o StrictHostKeyChecking=accept-new $pacote "${alvo}:/tmp/"
    if ($LASTEXITCODE -ne 0) { Write-Host "Falha no envio para $alvo - pulando." -ForegroundColor Red; continue }
    Write-Host ">>> 2/2 verificacoes + instalador" -ForegroundColor Cyan
    ssh -t -o PubkeyAuthentication=no $alvo $remoto
}
Write-Host ""
Write-Host "Terminou. Pode fechar esta janela e avisar o Claude (diga o 'status final' de cada servidor)." -ForegroundColor Green