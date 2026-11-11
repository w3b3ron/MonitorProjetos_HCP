#!/usr/bin/env bash
# Backup diário do banco do Monitor de Projetos (Linux). Guarda os últimos N dias e valida cada arquivo gerado.
#
# Variáveis (todas opcionais, com padrão entre parênteses):
#   BACKUP_DIR (./backups)  BACKUP_RETENTION_DAYS (14)  PGHOST, PGPORT, PGUSER, PGDATABASE (hcp_monitor)
#   A senha vem de PGPASSWORD ou do arquivo ~/.pgpass (preferível: o cron não precisa conter a senha).
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-14}"
DB="${PGDATABASE:-hcp_monitor}"
STAMP="$(date +%Y%m%d_%H%M%S)"
FILE="$BACKUP_DIR/${DB}_${STAMP}.dump"
LOG="$BACKUP_DIR/backup.log"

mkdir -p "$BACKUP_DIR"
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*" | tee -a "$LOG"; }

log "Iniciando backup de '$DB' em $FILE"
if ! pg_dump --format=custom --no-owner --file="$FILE.parcial" "$DB"; then
  rm -f "$FILE.parcial"
  log "ERRO: pg_dump falhou"
  exit 1
fi
# Só vira backup válido se o arquivo puder ser lido de volta e não estiver vazio.
if ! pg_restore --list "$FILE.parcial" >/dev/null 2>&1 || [ ! -s "$FILE.parcial" ]; then
  rm -f "$FILE.parcial"
  log "ERRO: o arquivo gerado não passou na verificação"
  exit 1
fi
mv "$FILE.parcial" "$FILE"
log "OK: $(du -h "$FILE" | cut -f1) gravados"

# Retenção: apaga somente arquivos de backup antigos desta rotina.
find "$BACKUP_DIR" -maxdepth 1 -name "${DB}_*.dump" -mtime +"$RETENTION_DAYS" -print -delete | while read -r old; do log "Removido por retenção: $old"; done
exit 0
