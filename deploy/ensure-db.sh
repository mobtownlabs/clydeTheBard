#!/usr/bin/env bash
# Make sure Clyde's database exists before the bot starts. Never overwrites, never creates empty.
#   ensure-db.sh <s3-bucket> <db_path>
# - DB exists: leave it alone.
# - DB missing: restore s3://<bucket>/migrate/clyde.db, verify it, then report row counts.
# - DB missing and nothing to restore: fail with instructions.
set -euo pipefail
BUCKET="$1"
DB="$2"
HERE="$(cd "$(dirname "$0")" && pwd)"

if [[ -e "$DB" ]]; then
  echo "database: present at $DB (left unchanged)"
  exit 0
fi

mkdir -p "$(dirname "$DB")"
TMP="$(mktemp "$(dirname "$DB")/.restore.XXXXXX")"
trap 'rm -f "$TMP"' EXIT
if ! aws s3 cp "s3://$BUCKET/migrate/clyde.db" "$TMP" >/dev/null 2>&1; then
  cat >&2 <<MSG
database: none at $DB and no s3://$BUCKET/migrate/clyde.db to restore.
Refusing to start the bot with an empty database.
To restore, copy the database you want to s3://$BUCKET/migrate/clyde.db
(for example from s3://$BUCKET/backups/) and run Deploy again.
MSG
  exit 1
fi

echo "database: restoring from s3://$BUCKET/migrate/clyde.db"
if ! bash "$HERE/db-report.sh" "$TMP"; then
  echo "database: restored file failed its integrity check; not installed" >&2
  exit 1
fi
mv "$TMP" "$DB"
trap - EXIT
echo "database: restored to $DB"
# Restore-once: retire the migrate object so a later rebuild can't silently restore stale data.
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
aws s3 mv "s3://$BUCKET/migrate/clyde.db" "s3://$BUCKET/migrate/restored-$STAMP.db" >/dev/null
echo "database: s3 migrate/clyde.db moved to migrate/restored-$STAMP.db"
