# Traz para o servidor os dados exportados da máquina antiga (exportar-dados.ps1):
#   pwsh -File importar-dados.ps1 -Arquivo SIGp-dados-AAAAMMDD-HHMMSS.tar.gz
# Os dados que já estão no servidor não são apagados: vão para dados-antes-<data>/. Os usuários e as senhas da tela vêm
# junto (cada pessoa entra com a mesma senha de antes). A API fica parada durante a troca (alguns segundos).
param([Parameter(Mandatory = $true)][string]$Arquivo, [switch]$Confirmar)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$raiz = $PSScriptRoot
Set-Location $raiz
$Arquivo = (Resolve-Path $Arquivo).Path
$hashArquivo = "$Arquivo.sha256"
if (Test-Path $hashArquivo) {
  $esperado = ((Get-Content $hashArquivo -Raw).Trim() -split '\s+')[0].ToLower()
  $atual = (Get-FileHash $Arquivo -Algorithm SHA256).Hash.ToLower()
  if ($esperado -ne $atual) { throw 'O arquivo não confere com o .sha256 (cópia incompleta ou alterada). Nada foi feito.' }
  Write-Host '    ok: arquivo confere com o .sha256' -ForegroundColor Green
} else { Write-Host '    sem o arquivo .sha256: a conferência da cópia foi pulada' -ForegroundColor Yellow }

$ts = Get-Date -Format 'yyyyMMdd-HHmmss'
$novo = Join-Path $raiz "dados-importando-$ts"
New-Item -ItemType Directory -Force -Path $novo | Out-Null
tar -xzf $Arquivo -C $novo
if ($LASTEXITCODE -ne 0 -or -not (Test-Path (Join-Path $novo 'sigp.db'))) { Remove-Item $novo -Recurse -Force; throw 'O arquivo não é uma exportação do SIGp (falta sigp.db).' }
$resumo = Get-Content (Join-Path $novo 'resumo.json') -Raw -Encoding utf8 | ConvertFrom-Json
if ((Get-FileHash (Join-Path $novo 'sigp.db') -Algorithm SHA256).Hash.ToLower() -ne $resumo.sha256_banco) {
  Remove-Item $novo -Recurse -Force; throw 'O banco dentro do arquivo não confere com o resumo da exportação. Nada foi feito.'
}
Write-Host "    No arquivo: locais $($resumo.locais) · notas recebidas $($resumo.notas_recebidas) · faturas $($resumo.faturas_locais) · usuários $($resumo.acesso_usuarios)"
if (-not $Confirmar) {
  $r = Read-Host '    Isso troca os dados deste servidor pelos do arquivo (os atuais ficam guardados em dados-antes-...). Digite IMPORTAR para seguir'
  if ($r -cne 'IMPORTAR') { Remove-Item $novo -Recurse -Force; Write-Host 'Nada foi feito.'; return }
}
Remove-Item (Join-Path $novo 'resumo.json') -Force
docker compose stop api | Out-Null
try {
  $dados = Join-Path $raiz 'dados'
  if (Test-Path $dados) { Move-Item $dados (Join-Path $raiz "dados-antes-$ts") }
  Move-Item $novo $dados
} finally { docker compose start api | Out-Null }
$porta = '5001'
$linha = Get-Content (Join-Path $raiz '.env') -Encoding utf8 | Where-Object { $_ -match '^SIGP_PORTA_API_LOCAL=' } | Select-Object -First 1
if ($linha) { $porta = $linha.Split('=', 2)[1] }
$fim = (Get-Date).AddSeconds(90)
while ($true) {
  try { if ((Invoke-RestMethod "http://127.0.0.1:$porta/api/health" -TimeoutSec 5).status -eq 'ok') { break } } catch { }
  if ((Get-Date) -gt $fim) { throw "A API não voltou em 90 s. Veja: docker compose logs api. Os dados anteriores estão em dados-antes-$ts." }
  Start-Sleep 3
}
Write-Host "Pronto: dados importados; os anteriores estão em dados-antes-$ts (apague quando conferir)." -ForegroundColor Green
if ($resumo.cofre_segredos) { Write-Host "  O cofre tem $($resumo.cofre_segredos) chave(s): elas só abrem com a SIGP_COFRE_CHAVE da máquina antiga (.env)." -ForegroundColor Yellow }
Write-Host '  Confira na tela: entre com o seu usuário de antes e veja locais, notas recebidas e faturas.'
