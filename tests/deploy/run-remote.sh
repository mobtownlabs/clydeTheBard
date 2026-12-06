# Sourced by run.sh: tests for deploy/remote-deploy.sh. Uses run.sh's helpers.
# Builds a release tarball from the working tree into the stub S3 dir, with a stub pip,
# stub systemctl/chown, and CLYDE_ROOT pointing at a temp dir.
remote_setup() {
  newtmp
  export CLYDE_ROOT="$T/root" CLYDE_PIP="$HERE/stubs/fake-pip" CLYDE_PYTHON="true" CLYDE_HEALTH_WAIT=0 CLYDE_UNIT_DIR="$T/units"
  export STUB_PARAMS='/clyde/config/ANTHROPIC_API_KEY\tsk-secret-value\n'
  mkdir -p "$CLYDE_ROOT/releases" "$CLYDE_ROOT/data" "$STUB_S3_DIR/deploy" "$CLYDE_UNIT_DIR"
  mkdb "$CLYDE_ROOT/data/clyde.db" 2
  (cd "$REPO" && tar -czf "$STUB_S3_DIR/deploy/clyde-abc123.tgz" bot.py requirements.txt deploy)
}

t=happy_path; remote_setup
out="$(bash "$REPO/deploy/remote-deploy.sh" bkt abc123 2>&1)"; rc=$?
if [[ $rc -eq 0 && "$(readlink "$CLYDE_ROOT/current")" == "$CLYDE_ROOT/releases/abc123-"* \
      && "$(echo "$out" | tail -1)" == "Deployed abc123" && "$out" != *"sk-secret-value"* \
      && -f "$CLYDE_UNIT_DIR/clyde-bot.service" && "$out" == *"table: messages rows: 2"* && "$out" == *"backups:"* ]] && grep -q "systemctl restart clyde-bot" "$STUB_LOG"; then pass $t
else fail $t "rc=$rc current=$(readlink "$CLYDE_ROOT/current") out=$(echo "$out" | tail -3)"; fi

t=pip_failure_keeps_current; remote_setup
mkdir -p "$CLYDE_ROOT/releases/old"; ln -sfn "$CLYDE_ROOT/releases/old" "$CLYDE_ROOT/current"
STUB_PIP_RC=1 bash "$REPO/deploy/remote-deploy.sh" bkt abc123 >/dev/null 2>&1; rc=$?
if [[ $rc -ne 0 && "$(readlink "$CLYDE_ROOT/current")" == "$CLYDE_ROOT/releases/old" ]] && ! grep -q "restart" "$STUB_LOG"; then pass $t
else fail $t "rc=$rc current=$(readlink "$CLYDE_ROOT/current")"; fi

t=redeploy_same_sha_failure_keeps_running_release; remote_setup
bash "$REPO/deploy/remote-deploy.sh" bkt abc123 >/dev/null 2>&1
echo marker > "$CLYDE_ROOT/current/marker"
STUB_PIP_RC=1 bash "$REPO/deploy/remote-deploy.sh" bkt abc123 >/dev/null 2>&1; rc=$?
if [[ $rc -ne 0 && -f "$CLYDE_ROOT/current/marker" && -f "$CLYDE_ROOT/current/bot.py" ]]; then pass $t; else fail $t "rc=$rc"; fi

t=missing_db_blocks_start; remote_setup
rm "$CLYDE_ROOT/data/clyde.db"
bash "$REPO/deploy/remote-deploy.sh" bkt abc123 >/dev/null 2>&1; rc=$?
if [[ $rc -ne 0 && ! -e "$CLYDE_ROOT/data/clyde.db" ]] && ! grep -q "restart" "$STUB_LOG"; then pass $t
else fail $t "rc=$rc"; fi

t=service_not_active_fails; remote_setup
mkdir -p "$CLYDE_ROOT/releases/old"; ln -sfn "$CLYDE_ROOT/releases/old" "$CLYDE_ROOT/current"
out="$(STUB_ACTIVE_RC=3 bash "$REPO/deploy/remote-deploy.sh" bkt abc123 2>&1)"; rc=$?
if [[ $rc -ne 0 && "$out" != *"Deployed"* && "$(readlink "$CLYDE_ROOT/current")" == "$CLYDE_ROOT/releases/old" ]]; then pass $t; else fail $t "rc=$rc current=$(readlink "$CLYDE_ROOT/current")"; fi

t=failed_start_does_not_print_chat_log; remote_setup
out="$(STUB_ACTIVE_RC=3 bash "$REPO/deploy/remote-deploy.sh" bkt abc123 2>&1)"
if [[ "$out" != *"PRIVATE CHAT LINE"* ]]; then pass $t; else fail $t "journal printed"; fi

t=crash_loop_fails; remote_setup
out="$(STUB_NRESTARTS="0 2" bash "$REPO/deploy/remote-deploy.sh" bkt abc123 2>&1)"; rc=$?
if [[ $rc -ne 0 && "$out" != *"Deployed"* ]]; then pass $t; else fail $t "rc=$rc"; fi

t=keeps_five_releases; remote_setup
for i in 1 2 3 4 5 6 7; do mkdir -p "$CLYDE_ROOT/releases/r$i"; touch -t "20260101000$i" "$CLYDE_ROOT/releases/r$i"; done
bash "$REPO/deploy/remote-deploy.sh" bkt abc123 >/dev/null 2>&1; rc=$?
n="$(ls -1 "$CLYDE_ROOT/releases" | wc -l | tr -d ' ')"
if [[ $rc -eq 0 && "$n" == 5 && "$(readlink "$CLYDE_ROOT/current")" == "$CLYDE_ROOT/releases/abc123-"* && -d "$(readlink "$CLYDE_ROOT/current")" ]]; then pass $t; else fail $t "rc=$rc n=$n"; fi

t=backup_uploads_consistent_copy; remote_setup
bout="$(bash "$REPO/deploy/backup.sh" bkt 2>&1)"; rc=$?
f="$(ls "$STUB_S3_DIR/backups/" 2>/dev/null | head -1)"
if [[ $rc -eq 0 && "$f" == clyde-*.db && "$(rows "$STUB_S3_DIR/backups/$f")" == 2 && "$bout" == *"integrity: ok"* ]]; then pass $t; else fail $t "rc=$rc file=$f"; fi
unset CLYDE_ROOT CLYDE_PIP CLYDE_PYTHON CLYDE_HEALTH_WAIT CLYDE_UNIT_DIR STUB_PARAMS
