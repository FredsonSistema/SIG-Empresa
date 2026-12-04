# Instala o SIGp no servidor da empresa (Windows ou Linux, com Docker e PowerShell 7):
#   pwsh -File instalar.ps1 -Dominio sigp.empresa.com.br -DominioN8n n8n.empresa.com.br
# Pode rodar de novo: o que já existe é mantido (chaves, certificado, banco, modelo da IA, workflows e conta do Google).
#   -PortaHttps 443 / -PortaHttp 80   portas da rede (padrão 443 e 80)
#   -IpRede 0.0.0.0                   endereço que atende a rede (padrão: todos os do servidor)
#   -PortaApiLocal 5001 / -PortaN8nLocal 5778   portas só do próprio servidor (127.0.0.1), para os scripts (n8n fora da 5678,
# Nenhuma chave vem no pacote: todas são geradas aqui, ficam no .env (fora do Git) e não são mostradas.
param(
  [Parameter(Mandatory = $true)][string]$Dominio,
  [Parameter(Mandatory = $true)][string]$DominioN8n,
  [int]$PortaHttps = 443, [int]$PortaHttp = 80, [string]$IpRede = '0.0.0.0',
  [int]$PortaApiLocal = 5001, [int]$PortaN8nLocal = 5778,
  [string]$Modelo = 'qwen2.5:3b',
  [switch]$SemPrimeiroAcesso,
  # Só para teste (o mesmo da entrega): locais, provedores e faturas inventados. Recusa gravar num banco que já tem locais.
  [switch]$ComBaseFicticia
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
if ($PSVersionTable.PSVersion.Major -lt 7) { throw 'Use o PowerShell 7 (pwsh). No Windows: winget install Microsoft.PowerShell. No Linux: pacote powershell.' }
$raiz = $PSScriptRoot
Set-Location $raiz
$envArquivo = Join-Path $raiz '.env'
function Etapa($n, $t) { Write-Host "`n[$n] $t" -ForegroundColor Cyan }
function Ok($t) { Write-Host "    ok: $t" -ForegroundColor Green }
function Ler-Env {
  $v = [ordered]@{}
  if (Test-Path $envArquivo) { Get-Content $envArquivo -Encoding utf8 | ForEach-Object { if ($_ -match '^([A-Z0-9_]+)=(.*)$') { $v[$matches[1]] = $matches[2] } } }
  return $v
}
function Segredo([int]$bytes = 32) {
  $b = New-Object byte[] $bytes
  [Security.Cryptography.RandomNumberGenerator]::Fill($b)
  return [Convert]::ToBase64String($b).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}
function Esperar([string]$o, [scriptblock]$teste, [int]$segundos = 240) {
  $fim = (Get-Date).AddSeconds($segundos)
  while ((Get-Date) -lt $fim) { try { if (& $teste) { return } } catch { }; Start-Sleep 3 }
  throw "$o não ficou pronto em $segundos s. Veja: docker compose logs"
}
$dicaRede = 'Confira o acesso do servidor à internet (proxy/firewall) para baixar imagens e o modelo.'
# A linha de comando do n8n divide o banco com o n8n já rodando; quando ele está gravando, a importação falha e passa
# na tentativa seguinte. Só o que segue falhando para a instalação.
$dicaN8n = 'O n8n continua recusando. Veja: docker logs sigp_empresa_n8n --tail 50'
function Repetir([string]$oque, [scriptblock]$comando, [int]$tentativas = 5, [string]$dica = $dicaRede) {
  for ($i = 1; $i -le $tentativas; $i++) {
    & $comando
    if ($LASTEXITCODE -eq 0) { return }
    if ($i -lt $tentativas) { Write-Host "    $oque falhou (tentativa $i de $tentativas); tentando de novo em 20 s (o que já baixou fica)." -ForegroundColor Yellow; Start-Sleep 20 }
  }
  throw "$oque falhou $tentativas vezes. $dica"
}
foreach ($d in $Dominio, $DominioN8n) { if ($d -notmatch '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$') { throw "Domínio inválido: $d (ex.: sigp.empresa.com.br)" } }
if ($Dominio -eq $DominioN8n) { throw 'O SIGp e o n8n precisam de domínios diferentes (ex.: sigp.empresa.com.br e n8n.empresa.com.br).' }

Etapa 1 'Docker'
docker info --format '{{.ServerVersion}}' *> $null
if ($LASTEXITCODE -ne 0) { throw 'O Docker não está respondendo. Ligue o Docker (Linux: sudo systemctl start docker) e rode de novo.' }
Ok 'Docker ligado'

Etapa 2 'Configuração e chaves (.env, valores não mostrados)'
$e = Ler-Env
if (-not $e['SIGP_API_KEY']) { $e['SIGP_API_KEY'] = 'sigp_' + (Segredo 24) }
if (-not $e['SIGP_COFRE_CHAVE']) { $e['SIGP_COFRE_CHAVE'] = Segredo 32 }
if (-not $e.Contains('SIGP_PDF_SENHA_CNPJS')) { $e['SIGP_PDF_SENHA_CNPJS'] = '' }
$sufixo = if ($PortaHttps -eq 443) { '' } else { ":$PortaHttps" }
$e['SIGP_DOMINIO'] = $Dominio; $e['SIGP_DOMINIO_N8N'] = $DominioN8n
$e['SIGP_URL_PUBLICA'] = "https://$Dominio$sufixo"; $e['SIGP_URL_N8N'] = "https://$DominioN8n$sufixo"; $e['SIGP_SUFIXO_PORTA'] = $sufixo
$e['SIGP_PORTA_HTTPS'] = "$PortaHttps"; $e['SIGP_PORTA_HTTP'] = "$PortaHttp"; $e['SIGP_IP_REDE'] = $IpRede
$e['SIGP_PORTA_API_LOCAL'] = "$PortaApiLocal"; $e['SIGP_PORTA_N8N_LOCAL'] = "$PortaN8nLocal"
$e['SIGP_OLLAMA_MODEL'] = $Modelo
$linhas = @('# SIGp no servidor da empresa. Gerado por instalar.ps1. Não envie para o Git nem mostre na tela.',
            '# Guarde uma cópia em local seguro: SIGP_COFRE_CHAVE é preciso para abrir as chaves do cofre num servidor novo.')
foreach ($k in $e.Keys) { $linhas += "$k=$($e[$k])" }
[IO.File]::WriteAllLines($envArquivo, [string[]]$linhas, (New-Object Text.UTF8Encoding $false))
if (-not $IsWindows) { chmod 600 $envArquivo }
Ok ".env pronto · $($e['SIGP_URL_PUBLICA']) · n8n $($e['SIGP_URL_N8N']) · modelo $Modelo"

Etapa 3 'Certificado HTTPS'
$certs = Join-Path $raiz 'certs'
New-Item -ItemType Directory -Force -Path $certs | Out-Null
if ((Test-Path (Join-Path $certs 'sigp.crt')) -and (Test-Path (Join-Path $certs 'sigp.key'))) {
  Ok 'certificado já existe em certs/ (mantido)'
} else {
  # Autoassinado, para os dois domínios. O navegador avisa até a TI trocar pelo certificado da empresa (mesmos nomes).
  Repetir 'Gerar o certificado' { docker run --rm -v "${certs}:/c" alpine/openssl req -x509 -newkey rsa:2048 -nodes -days 825 `
      -subj "/CN=$Dominio" -addext "subjectAltName=DNS:$Dominio,DNS:$DominioN8n" -keyout /c/sigp.key -out /c/sigp.crt 2>$null | Out-Null } 3
  if (-not $IsWindows) { chmod 644 (Join-Path $certs 'sigp.crt'); chmod 644 (Join-Path $certs 'sigp.key') }
  Ok 'certificado autoassinado gerado em certs/ (troque pelo da empresa: certs/sigp.crt e certs/sigp.key)'
}

Etapa 4 'Containers (a primeira vez baixa as imagens e compila: alguns minutos)'
New-Item -ItemType Directory -Force -Path (Join-Path $raiz 'dados') | Out-Null
Repetir 'Baixar as imagens' { docker compose pull --ignore-buildable }
Repetir 'Compilar a API e o OCR' { docker compose build }
Repetir 'Subir os containers' { docker compose up -d } 2 ("Veja a mensagem do Docker acima. 'ports are not available' = a porta " +
  "$PortaHttps, $PortaHttp, $PortaApiLocal ou $PortaN8nLocal já está em uso ou reservada no servidor: escolha outra (-PortaHttps ...).")
Ok 'containers no ar'

Etapa 5 "Modelo da IA local ($Modelo)"
Esperar 'IA local' { docker exec sigp_empresa_ollama ollama list *> $null; $LASTEXITCODE -eq 0 }
foreach ($m in $Modelo, 'embeddinggemma') {
  Repetir "Baixar o modelo $m" { docker exec sigp_empresa_ollama ollama pull $m | Out-Null }
}
Ok "modelos prontos ($Modelo e embeddinggemma, o das bases de conhecimento)"

Etapa 6 'Workflows do n8n'
$n8nLocal = "http://127.0.0.1:$PortaN8nLocal"
Esperar 'n8n' { (Invoke-WebRequest "$n8nLocal/healthz/readiness" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 }
# Credencial "Gmail account" vazia com o id que os workflows usam: depois é só preencher e conectar (README.md).
# Se já existe, fica como está (reimportar apagaria a conexão com o Google).
$idGmail = '6w8cHAuUwpPVa6tb'
docker exec sigp_empresa_n8n sh -c "n8n export:credentials --id=$idGmail --output=/tmp/sigp_c.json >/dev/null 2>&1; r=`$?; rm -f /tmp/sigp_c.json; exit `$r" *> $null
if ($LASTEXITCODE -ne 0) {
  $vazia = Join-Path ([IO.Path]::GetTempPath()) "sigp_gmail_$PID.json"
  [IO.File]::WriteAllText($vazia, "[{`"id`":`"$idGmail`",`"name`":`"Gmail account`",`"type`":`"gmailOAuth2`",`"data`":{`"clientId`":`"`",`"clientSecret`":`"`"}}]")
  try {
    docker cp $vazia sigp_empresa_n8n:/tmp/sigp_gmail.json | Out-Null
    Repetir 'Criar a credencial do Gmail no n8n' { docker exec sigp_empresa_n8n n8n import:credentials --input=/tmp/sigp_gmail.json *> $null } 4 $dicaN8n
  } finally { Remove-Item $vazia -Force -ErrorAction SilentlyContinue; docker exec sigp_empresa_n8n rm -f /tmp/sigp_gmail.json *> $null }
}
$wfs = Get-ChildItem (Join-Path $raiz 'n8n/workflows') -Filter '*.json'
foreach ($w in $wfs) {
  docker cp $w.FullName "sigp_empresa_n8n:/tmp/$($w.Name)" | Out-Null
  Repetir "Importar $($w.Name)" { docker exec sigp_empresa_n8n n8n import:workflow --input="/tmp/$($w.Name)" *> $null } 4 $dicaN8n
  docker exec sigp_empresa_n8n rm -f "/tmp/$($w.Name)" *> $null
}
# Já no ar: leitura de fatura PDF (aba Faturas), entrada manual e o backup diário do banco (03:00). Os do Gmail ficam
# para o ligar-gmail.ps1, depois de conectar a conta Google (publicar sem a credencial registraria erro a cada leitura).
foreach ($id in 'LNCrxFxvHfdDkqL2', 'sigpWF10EntradaMan', 'sigpManutencaoBanco', 'sigpWF05Eventos0') {
  Repetir "Publicar o workflow $id" { docker exec sigp_empresa_n8n n8n publish:workflow --id=$id *> $null } 4 $dicaN8n
}
docker restart sigp_empresa_n8n | Out-Null
Esperar 'n8n' { (Invoke-WebRequest "$n8nLocal/healthz/readiness" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 }
Ok "$($wfs.Count) workflows importados; leitura de PDF, entrada manual, backup diário e análises do SIG/SIE no ar"

Etapa 7 'Conferência'
$apiLocal = "http://127.0.0.1:$PortaApiLocal"
Esperar 'API do SIGp' { (Invoke-RestMethod "$apiLocal/api/health" -TimeoutSec 5).status -eq 'ok' }
Esperar 'HTTPS da tela' { (Invoke-WebRequest "https://127.0.0.1:$PortaHttps/health" -SkipCertificateCheck -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200 }
Ok "API e HTTPS respondendo"
if ($ComBaseFicticia) {
  docker cp (Join-Path $raiz 'ferramentas/base_ficticia.py') sigp_empresa_api:/tmp/base_ficticia.py | Out-Null
  docker exec sigp_empresa_api python /tmp/base_ficticia.py
  if ($LASTEXITCODE -ne 0) { Write-Host '    a base fictícia não foi gravada (veja a mensagem acima); o resto da instalação está pronto.' -ForegroundColor Yellow }
  docker exec sigp_empresa_api rm -f /tmp/base_ficticia.py *> $null
}

if (-not $SemPrimeiroAcesso) {
  Etapa 8 'Primeiro acesso (administrador da tela e do n8n)'
  try { & (Join-Path $raiz 'primeiro-acesso.ps1') -SigpUrl $apiLocal -N8nUrl $n8nLocal }
  catch { Write-Host "    $($_.Exception.Message)" -ForegroundColor Yellow; Write-Host "    Depois: pwsh -File primeiro-acesso.ps1 -SigpUrl $apiLocal -N8nUrl $n8nLocal" -ForegroundColor Yellow }
}
Write-Host "`nPronto." -ForegroundColor Green
Write-Host "  Tela do SIGp:  $($e['SIGP_URL_PUBLICA'])   (DNS interno apontando para este servidor)"
Write-Host "  n8n:           $($e['SIGP_URL_N8N'])"
# Impressão digital do certificado: o SIGp particular mostra a mesma em Configurações > SIGp empresa; confira antes de confiar.
try {
  $cert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 (Join-Path $certs 'sigp.crt')
  $hex = $cert.GetCertHashString([System.Security.Cryptography.HashAlgorithmName]::SHA256)
  Write-Host "  Certificado:   SHA-256 $(($hex -split '(..)' | Where-Object { $_ }) -join ':')"
} catch { Write-Host '  Certificado:   não foi possível ler certs/sigp.crt para mostrar a impressão digital.' -ForegroundColor Yellow }
Write-Host '  Próximos passos (README.md): trazer os dados (importar-dados.ps1), conectar o Gmail e ligar-gmail.ps1.'
