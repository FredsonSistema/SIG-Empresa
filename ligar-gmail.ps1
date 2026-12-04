# Liga os fluxos do Gmail no servidor da empresa, depois de conectar a conta Google no n8n (README.md, seção 6).
#   pwsh -File ligar-gmail.ps1            confere a conexão e publica os workflows do Gmail
#   pwsh -File ligar-gmail.ps1 -Desligar  tira do ar (para trocar de conta, por exemplo)
# Os workflows usam a credencial "Gmail account" que o instalador criou vazia; você só preenche e conecta.
# Nenhum token ou segredo é mostrado. A linha de comando do n8n divide o banco com o n8n rodando: quando ele está
# gravando, a publicação falha e passa na tentativa seguinte (até 4, com 20 s entre elas).
param([switch]$Desligar)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$container = 'sigp_empresa_n8n'
$porta = '5778'
$envArquivo = Join-Path $PSScriptRoot '.env'
if (Test-Path $envArquivo) {
  $linha = Get-Content $envArquivo -Encoding utf8 | Where-Object { $_ -match '^SIGP_PORTA_N8N_LOCAL=' } | Select-Object -First 1
  if ($linha) { $porta = $linha.Split('=', 2)[1] }
}
$n8nLocal = "http://127.0.0.1:$porta"
$credencial = '6w8cHAuUwpPVa6tb'  # "Gmail account": o mesmo id nos workflows e na credencial criada pelo instalador
$workflows = [ordered]@{
  '5sQcHD7eYRgHxqgK'    = 'WF-08 Receber notas fiscais do Gmail (a cada 5 min)'
  'ZKHVZUPuZzkkVqao'    = 'WF-09 Aplicar etiquetas Gmail às notas associadas'
  'sigpWF08Reetiquetar' = 'WF-08 utilitário: reaplicar a etiqueta SIGp/Importado'
  'sigpWF06Vencimen'    = 'WF-06 Vencimentos e alertas diários por e-mail'
  'sigpWF99Erros000'    = 'WF-99 Aviso de erro dos workflows'
}
function Ok($t) { Write-Host "    ok: $t" -ForegroundColor Green }
function Roda([string[]]$argumentos) {
  # Saída de erro de programa vira erro do script no PowerShell 5.1; o Continue vale só durante a chamada.
  $antes = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try { & docker @argumentos 2>$null | Out-Null; return ($LASTEXITCODE -eq 0) } finally { $ErrorActionPreference = $antes }
}
function RodaComRepeticao([string]$oque, [string[]]$argumentos, [int]$tentativas = 4) {
  for ($i = 1; $i -le $tentativas; $i++) {
    if (Roda $argumentos) { return }
    if ($i -lt $tentativas) { Write-Host "    $oque falhou (tentativa $i de $tentativas); tentando de novo em 20 s." -ForegroundColor Yellow; Start-Sleep 20 }
  }
  throw "Não foi possível $oque ($tentativas tentativas). Veja: docker logs $container --tail 50"
}

if (-not $Desligar) {
  # A credencial está conectada quando o Google já devolveu o token. A conferência roda dentro do container do n8n
  # (o arquivo temporário com a credencial decifrada é apagado na mesma chamada) e só devolve sim ou não.
  $conferir = "n8n export:credentials --id=$credencial --decrypted --output=/tmp/sigp_c.json >/dev/null 2>&1; " +
              "grep -q access_token /tmp/sigp_c.json; r=`$?; rm -f /tmp/sigp_c.json; exit `$r"
  if (-not (Roda @('exec', $container, 'sh', '-c', $conferir))) {
    throw ('A conta Google ainda não está conectada. No n8n abra Overview > Credentials > "Gmail account", cole o ' +
           'Client ID e o Client Secret, clique em "Sign in with Google" e autorize (README.md, seção 6). Depois rode de novo.')
  }
  Ok 'conta Google conectada no n8n'
}
$acao = if ($Desligar) { 'unpublish:workflow' } else { 'publish:workflow' }
$verbo = if ($Desligar) { 'desligar' } else { 'ligar' }
foreach ($id in $workflows.Keys) {
  RodaComRepeticao "$verbo $($workflows[$id])" @('exec', $container, 'n8n', $acao, "--id=$id")
  Ok "$(if ($Desligar) { 'desligado' } else { 'ligado' }): $($workflows[$id])"
}
docker restart $container | Out-Null
$fim = (Get-Date).AddSeconds(120)
while ($true) {
  try { if ((Invoke-WebRequest "$n8nLocal/healthz/readiness" -UseBasicParsing -TimeoutSec 5).StatusCode -eq 200) { break } } catch { }
  if ((Get-Date) -gt $fim) { throw "O n8n não voltou em 2 minutos. Veja: docker logs $container" }
  Start-Sleep 3
}
if ($Desligar) { Ok 'fluxos do Gmail fora do ar' }
else { Ok 'pronto: em até 5 minutos as faturas dos remetentes cadastrados aparecem em Notas recebidas' }
