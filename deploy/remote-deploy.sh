#!/usr/bin/env bash
# Runs on the server via SSM Run Command (see .github/workflows/deploy.yml).
#   remote-deploy.sh <s3-bucket> <git-sha>
# Prints only status, row counts and errors: never .env contents (Actions logs are public).
# Test overrides: CLYDE_ROOT, CLYDE_PIP, CLYDE_PYTHON, CLYDE_HEALTH_WAIT, CLYDE_UNIT_DIR.
set -euo pipefail
BUCKET="$1"
SHA="$2"
ROOT="${CLYDE_ROOT:-/opt/clyde}"
# A fresh directory per deploy, so re-deploying the running commit never touches it.
REL="$ROOT/releases/$SHA-$(date -u +%Y%m%d%H%M%S)-$$"
UNIT_DIR="${CLYDE_UNIT_DIR:-/etc/systemd/system}"
PYTHON="${CLYDE_PYTHON:-python3.11}"
DB="$ROOT/data/clyde.db"

echo "==> Unpacking $SHA"
mkdir -p "$REL"
trap '[[ "$(readlink "$ROOT/current" 2>/dev/null)" == "$REL" ]] || rm -rf "$REL"' EXIT
TGZ="$(mktemp)"
aws s3 cp "s3://$BUCKET/deploy/clyde-$SHA.tgz" "$TGZ" >/dev/null
tar -xzf "$TGZ" -C "$REL"
rm -f "$TGZ"

# Everything that can fail runs before `current` moves, so a failed deploy leaves the bot as it was.
echo "==> Installing dependencies"
"$PYTHON" -m venv "$REL/.venv"
"${CLYDE_PIP:-$REL/.venv/bin/pip}" install --quiet --disable-pip-version-check -r "$REL/requirements.txt"

echo "==> Checking database"
bash "$REL/deploy/ensure-db.sh" "$BUCKET" "$DB"
bash "$REL/deploy/db-report.sh" "$DB"
NEWEST="$(aws s3 ls "s3://$BUCKET/backups/" 2>/dev/null | awk '{print $4}' | grep '^clyde-.*\.db$' | sort | tail -1 || true)"
if [[ -z "$NEWEST" ]]; then
  echo "backups: none yet"
else
  DAY="${NEWEST#clyde-}"; DAY="${DAY%.db}"
  AGE=$(( ( $(date -u +%s) - $(date -u -d "$DAY" +%s 2>/dev/null || date -u -j -f %F "$DAY" +%s) ) / 86400 ))
  echo "backups: newest $NEWEST ($AGE days old)"
  if (( AGE > 2 )); then echo "WARNING: no backup in $AGE days — check clyde-backup.service" >&2; fi
fi

echo "==> Writing .env from Parameter Store"
bash "$REL/deploy/fetch-env.sh" "$REL/.env"
echo "$BUCKET" > "$REL/.deploy-bucket"
chown -R clyde:clyde "$REL" "$ROOT/data"

echo "==> Switching to $SHA"
PREV="$(readlink "$ROOT/current" 2>/dev/null || true)"
ln -sfn "$REL" "$ROOT/current"
install -m 644 "$REL"/deploy/systemd/*.service "$REL"/deploy/systemd/*.timer "$UNIT_DIR/"
systemctl daemon-reload
systemctl enable --now clyde-backup.timer
systemctl enable clyde-bot
systemctl restart clyde-bot

# Healthy = still active, with no automatic restarts since ours. (Restart=always can make a
# crash-looping bot look "active" at any single instant.)
R0="$(systemctl show -p NRestarts --value clyde-bot)"
sleep "${CLYDE_HEALTH_WAIT:-30}"
R1="$(systemctl show -p NRestarts --value clyde-bot)"
if ! systemctl is-active --quiet clyde-bot || [[ "$R1" != "$R0" ]]; then
  # Don't print the journal: it contains users' Discord messages and this output is public.
  echo "clyde-bot did not stay up after deploy (restarts: $R0 -> $R1)." >&2
  echo "See logs in a Session Manager shell: sudo journalctl -u clyde-bot -n 100" >&2
  if [[ -n "$PREV" && -d "$PREV" ]]; then
    ln -sfn "$PREV" "$ROOT/current"
    systemctl restart clyde-bot || true
    echo "Rolled back to $(basename "$PREV")." >&2
  fi
  exit 1
fi

# Keep the five newest releases.
ls -1dt "$ROOT"/releases/* | tail -n +6 | xargs -r rm -rf
echo "Deployed $SHA"
