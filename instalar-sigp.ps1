# Teste do SIGp da empresa num Windows sem nada instalado, como no pacote da entrega, mas pelo navegador (HTTPS).
# Clique duas vezes em "Instalar SIGp.cmd" (na pasta do pacote, copiada ou clonada para este computador).
# O que ele faz, pulando o que a máquina já tem:
#   1. confere a máquina (64 bits, memória, disco e virtualização);
#   2. liga o WSL 2, se faltar: pede permissão de administrador uma vez e reinicia; depois do reinício continua sozinho;
#   3. instala o Docker Desktop no modo do usuário (sem administrador) e aceita a licença; liga o Docker e espera;
#   4. baixa o PowerShell 7 portátil (sem administrador);
#   5. roda o instalar.ps1 do pacote com o endereço de teste https://sigp.localhost e a base fictícia; no fim pede o seu
#      nome e a sua senha para criar o acesso;
#   6. confia no certificado de teste só para o seu usuário (o Windows pergunta), cria o atalho "SIGp" e abre o navegador.
# Opções (variáveis de ambiente, antes de rodar):
#   $env:SIGP_DOMINIO = 'sigp.localhost'; $env:SIGP_DOMINIO_N8N = 'n8n.localhost'   endereços (padrão: só este computador)
#   $env:SIGP_PORTA_HTTPS = '443'; $env:SIGP_PORTA_HTTP = '80'                       portas (troque se estiverem em uso)
#   $env:SIGP_IP_REDE = '0.0.0.0'          deixa outros computadores da rede abrirem (padrão: só este, 127.0.0.1)
#   $env:SIGP_SEM_BASE_FICTICIA = '1'      instala com o banco vazio (para importar os dados reais)
#   $env:SIGP_SEM_CERTIFICADO = '1'        não pede ao Windows para confiar no certificado de teste (o navegador avisa)
# O servidor de verdade não usa este arquivo: lá é  pwsh -File instalar.ps1 -Dominio ... -DominioN8n ...  (README.md).
# Funciona no Windows PowerShell 5.1 (o que já vem no Windows). Nenhuma chave ou senha é mostrada ou gravada aqui.
& {
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }

$pasta = $PSScriptRoot
$urlDocker = 'https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe'
$versaoPwsh = '7.4.6'
$urlPwsh = "https://github.com/PowerShell/PowerShell/releases/download/v$versaoPwsh/PowerShell-$versaoPwsh-win-x64.zip"
$local = Join-Path $env:LOCALAPPDATA 'SIGp-instalador'  # downloads e o PowerShell portátil (não é a pasta de dados do SIGp)
$retomar = "powershell.exe -NoProfile -ExecutionPolicy Bypass -NoExit -File `"$(Join-Path $pasta 'instalar-sigp.ps1')`""
$chaveRunOnce = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce'
$dominio = if ($env:SIGP_DOMINIO) { $env:SIGP_DOMINIO } else { 'sigp.localhost' }
$dominioN8n = if ($env:SIGP_DOMINIO_N8N) { $env:SIGP_DOMINIO_N8N } else { 'n8n.localhost' }
$portaHttps = if ($env:SIGP_PORTA_HTTPS) { $env:SIGP_PORTA_HTTPS } else { '443' }
$portaHttp = if ($env:SIGP_PORTA_HTTP) { $env:SIGP_PORTA_HTTP } else { '80' }
$ipRede = if ($env:SIGP_IP_REDE) { $env:SIGP_IP_REDE } else { '127.0.0.1' }
# Portas só deste computador (API e n8n, para os scripts): 5101 e 5778, para conviver com o pacote da entrega (5001 e 5678).
$portaApi = if ($env:SIGP_PORTA_API_LOCAL) { $env:SIGP_PORTA_API_LOCAL } else { '5101' }
$portaN8n = if ($env:SIGP_PORTA_N8N_LOCAL) { $env:SIGP_PORTA_N8N_LOCAL } else { '5778' }
$sufixo = if ($portaHttps -eq '443') { '' } else { ":$portaHttps" }
$endereco = "https://$dominio$sufixo"

function Passo($n, $texto) { Write-Host "`n[$n/6] $texto" -ForegroundColor Cyan }
function Ok($texto) { Write-Host "    ok: $texto" -ForegroundColor Green }
function Info($texto) { Write-Host "    $texto" }
function Baixar($url, $destino) {
  Info "baixando $(Split-Path $destino -Leaf)..."
  Invoke-WebRequest $url -OutFile $destino -UseBasicParsing
}
function Docker-Exe {
  $c = Get-Command docker.exe -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  foreach ($d in (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop'), (Join-Path $env:ProgramFiles 'Docker\Docker')) {
    $e = Join-Path $d 'resources\bin\docker.exe'
    if (Test-Path $e) { return $e }
  }
  return $null
}
function Roda-Ok([string]$exe, [string[]]$argumentos) {
  $antes = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try { & $exe @argumentos 2>$null | Out-Null; return ($LASTEXITCODE -eq 0) } catch { return $false } finally { $ErrorActionPreference = $antes }
}
function Docker-Ligado($exe) { return (Roda-Ok $exe @('info', '--format', '{{.ServerVersion}}')) }
function Porta-Ocupada([int]$p, [string[]]$outrosContainers) {
  # Ocupada por um programa do Windows ou por um container que não é deste SIGp (ex.: o pacote da entrega).
  if ($outrosContainers | Where-Object { $_ -match ":$p->" }) { return $true }
  return [bool](Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue |
    Where-Object { (Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).ProcessName -notmatch 'docker|wslrelay|vpnkit|com.docker' })
}

Write-Host 'Teste do SIGp da empresa (pelo navegador)' -ForegroundColor Cyan
Write-Host "Pasta: $pasta · endereço: $endereco"
if (-not (Test-Path (Join-Path $pasta 'instalar.ps1'))) { throw 'Rode este arquivo de dentro da pasta do pacote da empresa (onde está o instalar.ps1).' }

# 1. A máquina
Passo 1 'Conferindo a máquina'
if (-not [Environment]::Is64BitOperatingSystem) { throw 'O SIGp precisa do Windows de 64 bits.' }
$memGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
if ($memGb -lt 8) { Write-Host "    atenção: $memGb GB de memória (o mínimo é 8 GB); a IA pode ficar lenta ou parar." -ForegroundColor Yellow }
New-Item -ItemType Directory -Force -Path $local | Out-Null
$livreGb = [math]::Round((Get-PSDrive ($pasta.Substring(0, 1))).Free / 1GB)
if ($livreGb -lt 15) { throw "Só $livreGb GB livres no disco de $pasta; são precisos 15 GB (imagens, modelo de IA e banco)." }
$cs = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
if (-not $cs.HypervisorPresent -and -not $cpu.VirtualizationFirmwareEnabled) {
  throw ('A virtualização está desligada na BIOS/UEFI. Ligue a opção "Intel VT-x", "Intel Virtualization Technology" ou ' +
         '"AMD-V/SVM" na BIOS do computador e rode de novo.')
}
Ok "$memGb GB de memória, $livreGb GB livres, virtualização ligada"

# 2. WSL 2
Passo 2 'WSL 2'
if (-not (Roda-Ok 'wsl.exe' @('--version'))) {
  Info 'o WSL 2 não está instalado. O Windows vai pedir permissão de administrador (uma vez só).'
  $p = Start-Process wsl.exe -ArgumentList '--install', '--no-distribution' -Verb RunAs -Wait -PassThru
  if ($p.ExitCode -ne 0) { throw "A instalação do WSL falhou (código $($p.ExitCode)). Rode 'wsl --install' como administrador e depois este arquivo de novo." }
  New-Item -Path $chaveRunOnce -Force | Out-Null
  Set-ItemProperty -Path $chaveRunOnce -Name 'SIGp-empresa-instalacao' -Value $retomar
  Write-Host "`n    O WSL foi instalado e o Windows precisa reiniciar. Depois de entrar de novo, a instalação continua sozinha." -ForegroundColor Yellow
  $r = Read-Host '    Reiniciar agora? (S/N)'
  if ($r -match '^[sS]') { Restart-Computer -Force } else { Info 'Reinicie quando puder; a instalação continua depois.' }
  return
}
Ok 'WSL 2 instalado'

# 3. Docker Desktop no modo do usuário
Passo 3 'Docker Desktop'
$docker = Docker-Exe
if (-not $docker) {
  $inst = Join-Path $local 'DockerDesktopInstaller.exe'
  Baixar $urlDocker $inst
  Info 'instalando (alguns minutos)...'
  $p = Start-Process $inst -ArgumentList 'install', '--user', '--quiet', '--accept-license' -Wait -PassThru
  if ($p.ExitCode -ne 0) { throw "A instalação do Docker Desktop falhou (código $($p.ExitCode))." }
  Remove-Item $inst -Force -ErrorAction SilentlyContinue
  $docker = Docker-Exe
  if (-not $docker) { throw 'O Docker Desktop foi instalado, mas o docker.exe não foi encontrado. Reinicie o computador e rode de novo.' }
}
$binDocker = Split-Path $docker
if (($env:Path -split ';') -notcontains $binDocker) { $env:Path = "$binDocker;$env:Path" }
if (-not (Docker-Ligado $docker)) {
  $app = Join-Path (Split-Path (Split-Path $binDocker)) 'Docker Desktop.exe'
  Info 'ligando o Docker (a primeira vez leva alguns minutos)...'
  if (Test-Path $app) { Start-Process $app }
  $fim = (Get-Date).AddMinutes(10)
  while (-not (Docker-Ligado $docker)) {
    if ((Get-Date) -gt $fim) { throw 'O Docker não ligou em 10 minutos. Abra o Docker Desktop, espere "Engine running" e rode de novo.' }
    Start-Sleep 5
  }
}
Ok 'Docker ligado'
$outros = @(& $docker ps --format '{{.Names}}|{{.Ports}}' 2>$null | Where-Object { $_ -notmatch '^sigp_empresa_' })
$variavel = @{ $portaHttps = 'SIGP_PORTA_HTTPS'; $portaHttp = 'SIGP_PORTA_HTTP'; $portaApi = 'SIGP_PORTA_API_LOCAL'; $portaN8n = 'SIGP_PORTA_N8N_LOCAL' }
foreach ($p in $portaHttps, $portaHttp, $portaApi, $portaN8n) {
  if (Porta-Ocupada ([int]$p) $outros) { throw "A porta $p já está em uso neste computador. Escolha outra antes de rodar, por exemplo: `$env:$($variavel[$p]) = '$([int]$p + 4000)'" }
}
Ok "portas $portaHttps, $portaHttp, $portaApi e $portaN8n livres"

# 4. PowerShell 7 portátil
Passo 4 'PowerShell 7'
$pwsh = (Get-Command pwsh.exe -ErrorAction SilentlyContinue).Source
if (-not $pwsh) {
  $dirPwsh = Join-Path $local "pwsh-$versaoPwsh"
  $pwsh = Join-Path $dirPwsh 'pwsh.exe'
  if (-not (Test-Path $pwsh)) {
    $zip = Join-Path $local 'pwsh.zip'
    Baixar $urlPwsh $zip
    Expand-Archive $zip -DestinationPath $dirPwsh -Force
    Remove-Item $zip -Force
  }
  $pathUsuario = [Environment]::GetEnvironmentVariable('Path', 'User')
  if (($pathUsuario -split ';') -notcontains $dirPwsh) { [Environment]::SetEnvironmentVariable('Path', ($pathUsuario.TrimEnd(';') + ";$dirPwsh").TrimStart(';'), 'User') }
}
Get-ChildItem $pasta -Recurse -File -Include *.ps1, *.cmd | Unblock-File
Ok 'PowerShell 7 pronto'

# 5. O instalador do pacote
Passo 5 'Instalando o SIGp (a primeira vez baixa uns 5 GB: de 15 a 40 minutos; se a rede cair, ele tenta de novo)'
$args5 = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $pasta 'instalar.ps1'),
           '-Dominio', $dominio, '-DominioN8n', $dominioN8n, '-PortaHttps', $portaHttps, '-PortaHttp', $portaHttp, '-IpRede', $ipRede,
           '-PortaApiLocal', $portaApi, '-PortaN8nLocal', $portaN8n)
if ($env:SIGP_SEM_BASE_FICTICIA -ne '1') { $args5 += '-ComBaseFicticia' }
& $pwsh @args5
if ($LASTEXITCODE -ne 0) { throw 'O instalador parou com erro (veja a mensagem acima). Corrija e rode de novo: o que já foi feito é mantido.' }

# 6. Certificado de teste, atalho e navegador
Passo 6 'Certificado, atalho e navegador'
$crt = Join-Path $pasta 'certs\sigp.crt'
$cert = New-Object Security.Cryptography.X509Certificates.X509Certificate2 $crt
$loja = New-Object Security.Cryptography.X509Certificates.X509Store 'Root', 'CurrentUser'
$loja.Open('ReadWrite')
try {
  if ($env:SIGP_SEM_CERTIFICADO -eq '1') { Info 'SIGP_SEM_CERTIFICADO=1: o navegador vai avisar que a conexão não é particular (Avançado > Continuar).' }
  elseif (-not ($loja.Certificates | Where-Object Thumbprint -eq $cert.Thumbprint)) {
    Info 'o Windows vai perguntar se pode confiar no certificado de teste do SIGp (só para o seu usuário): responda Sim.'
    try { $loja.Add($cert); Ok 'certificado de teste confiável para o seu usuário (sem aviso no Edge e no Chrome)' }
    catch { Info 'certificado não adicionado: o navegador vai avisar que a conexão não é particular; clique em Avançado > Continuar.' }
  } else { Ok 'certificado de teste já confiável' }
} finally { $loja.Close() }
$atalho = Join-Path ([Environment]::GetFolderPath('Desktop')) 'SIGp.url'
[IO.File]::WriteAllLines($atalho, [string[]]@('[InternetShortcut]', "URL=$endereco/agencias.html"))
Remove-ItemProperty -Path $chaveRunOnce -Name 'SIGp-empresa-instalacao' -ErrorAction SilentlyContinue
Ok 'atalho "SIGp" na área de trabalho (abre no navegador)'
Start-Process "$endereco/agencias.html"
Write-Host "`nPronto. Entre com o usuário e a senha que você criou." -ForegroundColor Green
Write-Host "  Tela do SIGp: $endereco   ·   n8n: https://$dominioN8n$sufixo"
Write-Host "  Guarde num lugar seguro (é só desta máquina): $pasta\.env"
}
