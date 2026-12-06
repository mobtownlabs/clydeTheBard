#!/usr/bin/env bash
# Nightly: consistent copy of Clyde's database to s3://<bucket>/backups/clyde-<date>.db
#   backup.sh [s3-bucket]   (default: bucket recorded by the last deploy)
set -euo pipefail
ROOT="${CLYDE_ROOT:-/opt/clyde}"
BUCKET="${1:-$(cat "$ROOT/current/.deploy-bucket")}"
TMP="$(mktemp)"
trap 'rm -f "$TMP"' EXIT
HERE="$(cd "$(dirname "$0")" && pwd)"
sqlite3 "$ROOT/data/clyde.db" ".backup '$TMP'"
bash "$HERE/db-report.sh" "$TMP"
aws s3 cp "$TMP" "s3://$BUCKET/backups/clyde-$(date -u +%F).db" >/dev/null
echo "Backed up to s3://$BUCKET/backups/clyde-$(date -u +%F).db"
