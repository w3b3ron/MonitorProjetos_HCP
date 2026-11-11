<#
 Backup diário do banco do Monitor de Projetos (Windows). Guarda os últimos N dias e valida cada arquivo gerado.

 Uso:  powershell -ExecutionPolicy Bypass -File backup_banco.ps1 -Destino D:\Backups\MonitorProjetos
 Parâmetros opcionais: -Banco hcp_monitor  -Dias 14  -PgBin "C:\Program Files\PostgreSQL\16\bin"
 Senha do PostgreSQL: defina a variável de ambiente PGPASSWORD na conta que executa a tarefa, ou use o arquivo
 %APPDATA%\postgresql\pgpass.conf (preferível: a senha não fica no agendador). PGHOST, PGPORT e PGUSER também são lidos.
#>
param(
  [Parameter(Mandatory = $true)][string]$Destino,
  [string]$Banco = $(if ($env:PGDATABASE) { $env:PGDATABASE } else { "hcp_monitor" }),
  [int]$Dias = 14,
  [string]$PgBin = "C:\Program Files\PostgreSQL\16\bin"
)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $Destino | Out-Null
$log = Join-Path $Destino "backup.log"
function Log($m) { "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $m" | Tee-Object -FilePath $log -Append }

$arquivo = Join-Path $Destino ("{0}_{1}.dump" -f $Banco, (Get-Date -Format "yyyyMMdd_HHmmss"))
$parcial = "$arquivo.parcial"
Log "Iniciando backup de '$Banco' em $arquivo"
try {
  & "$PgBin\pg_dump.exe" --format=custom --no-owner --file="$parcial" $Banco
  if ($LASTEXITCODE -ne 0) { throw "pg_dump terminou com código $LASTEXITCODE" }
  & "$PgBin\pg_restore.exe" --list "$parcial" *> $null
  if ($LASTEXITCODE -ne 0 -or (Get-Item $parcial).Length -eq 0) { throw "o arquivo gerado não passou na verificação" }
  Move-Item -Force $parcial $arquivo
  Log ("OK: {0:N1} MB gravados" -f ((Get-Item $arquivo).Length / 1MB))
} catch {
  if (Test-Path $parcial) { Remove-Item -Force $parcial }
  Log "ERRO: $_"
  exit 1
}

# Retenção: apaga somente arquivos de backup antigos desta rotina.
Get-ChildItem -Path $Destino -Filter "${Banco}_*.dump" | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$Dias) } | ForEach-Object {
  Remove-Item -Force $_.FullName
  Log "Removido por retenção: $($_.Name)"
}
exit 0
