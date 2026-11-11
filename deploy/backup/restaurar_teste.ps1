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
$teste = "${Banco}_restauracao_teste"
$tabelas = "users","projects","history","units","project_responsibles","project_views","audit_log","audit_log_viewers"
function Contar($db, $t) { $r = & "$PgBin\psql.exe" -tA -d $db -c "SELECT count(*) FROM $t" 2>$null; if ($LASTEXITCODE -eq 0) { $r.Trim() } else { "ausente" } }

& "$PgBin\psql.exe" -d postgres -qc "DROP DATABASE IF EXISTS `"$teste`"" -c "CREATE DATABASE `"$teste`""
try {
  & "$PgBin\pg_restore.exe" --no-owner --dbname=$teste $Arquivo
  $diferente = $false
  "{0,-24} {1,12} {2,12}" -f "tabela","origem","restaurado"
  foreach ($t in $tabelas) {
    $a = Contar $Banco $t; $b = Contar $teste $t
    $m = ""; if ($a -ne $b) { $m = "  <-- diferente (pode ser normal se o banco recebeu alterações depois do backup)"; $diferente = $true }
    "{0,-24} {1,12} {2,12}{3}" -f $t,$a,$b,$m
  }
  if ($diferente) { "Restauração concluída; confira as diferenças acima." } else { "Restauração conferida: todas as tabelas batem." }
} finally {
  & "$PgBin\psql.exe" -d postgres -qc "DROP DATABASE IF EXISTS `"$teste`"" | Out-Null
}
