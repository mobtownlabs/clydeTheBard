#!/usr/bin/env bash
# Print the integrity check and per-table row counts for a SQLite database.
#   db-report.sh <db_path>
# Output (stable, used to compare old and new servers during migration):
#   integrity: ok
#   table: <name> rows: <n>      (one per table, sorted by name)
set -euo pipefail
DB="$1"
result="$(sqlite3 "$DB" "PRAGMA integrity_check" 2>&1 | head -1)" || true
if [[ "$result" != "ok" ]]; then
  echo "integrity: FAILED ($result)"
  exit 1
fi
echo "integrity: ok"
sqlite3 "$DB" "select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name" |
while IFS= read -r table; do
  echo "table: $table rows: $(sqlite3 "$DB" "select count(*) from \"$table\"")"
done
