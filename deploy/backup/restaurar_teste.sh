#!/usr/bin/env bash
# Teste de restauração: restaura um backup em um banco TEMPORÁRIO, compara a contagem de registros com o banco
# de origem e apaga o temporário. Não altera o banco de produção.
#
# Uso: ./restaurar_teste.sh caminho/do/arquivo.dump [banco_origem]
set -euo pipefail

DUMP="${1:?Informe o arquivo de backup (.dump)}"
SOURCE_DB="${2:-${PGDATABASE:-hcp_monitor}}"
TEST_DB="${SOURCE_DB}_restauracao_teste"
TABLES=(users projects history units project_responsibles project_views audit_log audit_log_viewers)

count() { psql -tA -d "$1" -c "SELECT count(*) FROM $2" 2>/dev/null || echo "ausente"; }

psql -d postgres -qc "DROP DATABASE IF EXISTS \"$TEST_DB\"" -c "CREATE DATABASE \"$TEST_DB\""
trap 'psql -d postgres -qc "DROP DATABASE IF EXISTS \"$TEST_DB\"" >/dev/null' EXIT
pg_restore --no-owner --dbname="$TEST_DB" "$DUMP"

status=0
printf '%-24s %12s %12s\n' tabela origem restaurado
for table in "${TABLES[@]}"; do
  a="$(count "$SOURCE_DB" "$table")"; b="$(count "$TEST_DB" "$table")"
  mark=""; [ "$a" != "$b" ] && mark="  <-- diferente (pode ser normal se o banco recebeu alterações depois do backup)" && status=2
  printf '%-24s %12s %12s%s\n' "$table" "$a" "$b" "$mark"
done
[ "$status" = 0 ] && echo "Restauração conferida: todas as tabelas batem." || echo "Restauração concluída; confira as diferenças acima."
exit $status
