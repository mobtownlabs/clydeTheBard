#!/usr/bin/env bash
# Write Clyde's .env from SSM parameters under /clyde/config/ (names kept as-is).
#   fetch-env.sh <out_path>
# Prints nothing on stdout: values must never reach deploy logs (the repo is public).
set -euo pipefail
REGION="${AWS_REGION:-us-east-1}"
OUT="$1"
TMP="$(mktemp)"
chmod 600 "$TMP"
trap 'rm -f "$TMP"' EXIT

aws ssm get-parameters-by-path --region "$REGION" --path /clyde/config/ --with-decryption \
  --query 'Parameters[].[Name,Value]' --output text |
while IFS=$'\t' read -r name value; do
  [[ -n "$name" ]] || continue
  key="${name##*/}"
  # python-dotenv, bash and systemd all read single-quoted values literally; none can escape a
  # single quote inside one, so such a value is skipped (named, never printed).
  if [[ "$value" == *"'"* ]]; then
    echo "fetch-env: skipped $name, its value contains a single quote" >&2
    continue
  fi
  printf "%s='%s'\n" "$key" "$value"
done > "$TMP"

grep -q '^DATABASE_PATH=' "$TMP" || echo "DATABASE_PATH='/opt/clyde/data/clyde.db'" >> "$TMP"
grep -q '^MAX_HISTORY_MESSAGES=' "$TMP" || echo "MAX_HISTORY_MESSAGES='50'" >> "$TMP"

install -m 600 "$TMP" "$OUT"
