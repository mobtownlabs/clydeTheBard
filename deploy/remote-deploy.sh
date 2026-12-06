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

echo "==> Writing .env from Parameter Store"
bash "$REL/deploy/fetch-env.sh" "$REL/.env"
echo "$BUCKET" > "$REL/.deploy-bucket"
chown -R clyde:clyde "$REL" "$ROOT/data"

echo "==> Switching to $SHA"
ln -sfn "$REL" "$ROOT/current"
install -m 644 "$REL"/deploy/systemd/*.service "$REL"/deploy/systemd/*.timer "$UNIT_DIR/"
systemctl daemon-reload
systemctl enable --now clyde-backup.timer
systemctl enable clyde-bot
systemctl restart clyde-bot

sleep "${CLYDE_HEALTH_WAIT:-15}"
if ! systemctl is-active --quiet clyde-bot; then
  echo "clyde-bot is not running after deploy. Recent log:" >&2
  journalctl -u clyde-bot -n 30 --no-pager >&2 || true
  exit 1
fi

# Keep the five newest releases.
ls -1dt "$ROOT"/releases/* | tail -n +6 | xargs -r rm -rf
echo "Deployed $SHA"
