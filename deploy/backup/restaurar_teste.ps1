<#
 Teste de restauração (Windows): restaura um backup em um banco TEMPORÁRIO, compara a contagem de registros com
 o banco de origem e apaga o temporário. Não altera o banco de produção.
 Uso: powershell -ExecutionPolicy Bypass -File restaurar_teste.ps1 -Arquivo D:\Backups\hcp_monitor_20261111_020000.dump
#>
param(
  [Parameter(Mandatory = $true)][string]$Arquivo,
  [string]$Banco = $(if ($env:PGDATABASE) { $env:PGDATABASE } else { "hcp_monitor" }),
  [string]$PgBin = "C:\Program Files\PostgreSQL\16\bin"
)
$ErrorActionPreference = "Stop"
$prefixo = ($Banco -replace '[^A-Za-z0-9_]', '_')
if ($prefixo.Length -gt 24) { $prefixo = $prefixo.Substring(0, 24) }
$teste = "${prefixo}_restore_$([guid]::NewGuid().ToString('N').Substring(0, 12))"
$tabelas = "users","projects","history","units","project_responsibles","project_views","audit_log","audit_log_viewers"
if (-not (Test-Path -LiteralPath $Arquivo -PathType Leaf)) {
  throw "Arquivo de backup não encontrado: $Arquivo"
}
function Contar($db, $t) {
  $r = & "$PgBin\psql.exe" -v ON_ERROR_STOP=1 -tA -d $db -c "SELECT count(*) FROM $t"
  if ($LASTEXITCODE -ne 0) { throw "Não foi possível contar os registros de $t em $db" }
  $value = ($r | Out-String).Trim()
  if ($value -notmatch '^\d+$') { throw "Contagem inválida para $t em $db`: $value" }
  return $value
}

$criado = $false
& "$PgBin\psql.exe" -v ON_ERROR_STOP=1 -d postgres -qc "CREATE DATABASE `"$teste`""
if ($LASTEXITCODE -ne 0) { throw "Não foi possível criar o banco temporário $teste; nenhum banco existente foi removido." }
$criado = $true
try {
  & "$PgBin\pg_restore.exe" --exit-on-error --no-owner --dbname=$teste $Arquivo
  if ($LASTEXITCODE -ne 0) { throw "pg_restore terminou com código $LASTEXITCODE" }
  $diferente = $false
  "{0,-24} {1,12} {2,12}" -f "tabela","origem","restaurado"
  foreach ($t in $tabelas) {
    $a = Contar $Banco $t; $b = Contar $teste $t
    $m = ""; if ($a -ne $b) { $m = "  <-- diferente (pode ser normal se o banco recebeu alterações depois do backup)"; $diferente = $true }
    "{0,-24} {1,12} {2,12}{3}" -f $t,$a,$b,$m
  }
  if ($diferente) { "Restauração concluída; confira as diferenças acima." } else { "Restauração conferida: todas as tabelas batem." }
} finally {
  if ($criado) {
    & "$PgBin\psql.exe" -v ON_ERROR_STOP=1 -d postgres -qc "DROP DATABASE `"$teste`""
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível remover o banco temporário $teste" }
  }
}
