#!/usr/bin/env bash
# Tests for deploy/*.sh. Plain bash; needs sqlite3. Run: bash tests/deploy/run.sh
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
export PATH="$HERE/stubs:$PATH"
FAILS=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1: $2"; FAILS=$((FAILS + 1)); }
newtmp() { T="$(mktemp -d)"; export STUB_S3_DIR="$T/s3" STUB_LOG="$T/aws.log"; mkdir -p "$STUB_S3_DIR"; }
mkdb() { sqlite3 "$1" "create table messages(id integer primary key, body text); create table personas(name text);"; for _ in $(seq "$2"); do sqlite3 "$1" "insert into messages(body) values('hi')"; done; }
rows() { sqlite3 "$1" "select count(*) from messages"; }

# ---------------------------------------------------------------- ensure-db.sh
t=no_db_no_migrate_fails; newtmp
out="$(bash "$REPO/deploy/ensure-db.sh" bkt "$T/data/clyde.db" 2>&1)"; rc=$?
if [[ $rc -ne 0 && "$out" == *"migrate/clyde.db"* && ! -e "$T/data/clyde.db" ]]; then pass $t; else fail $t "rc=$rc exists=$([[ -e $T/data/clyde.db ]] && echo y) out=$out"; fi

t=restore_from_migrate; newtmp
mkdir -p "$STUB_S3_DIR/migrate"; mkdb "$STUB_S3_DIR/migrate/clyde.db" 3
out="$(bash "$REPO/deploy/ensure-db.sh" bkt "$T/data/clyde.db" 2>&1)"; rc=$?
if [[ $rc -eq 0 && -f "$T/data/clyde.db" && "$out" == *"integrity: ok"* && "$out" == *"table: messages rows: 3"* ]]; then pass $t; else fail $t "rc=$rc out=$out"; fi

t=existing_db_never_overwritten; newtmp
mkdir -p "$STUB_S3_DIR/migrate" "$T/data"; mkdb "$STUB_S3_DIR/migrate/clyde.db" 3; mkdb "$T/data/clyde.db" 5
before="$(shasum -a 256 "$T/data/clyde.db" | cut -d' ' -f1)"
bash "$REPO/deploy/ensure-db.sh" bkt "$T/data/clyde.db" >/dev/null 2>&1; rc=$?
after="$(shasum -a 256 "$T/data/clyde.db" | cut -d' ' -f1)"
if [[ $rc -eq 0 && "$before" == "$after" && "$(rows "$T/data/clyde.db")" == 5 ]]; then pass $t; else fail $t "rc=$rc rows=$(rows "$T/data/clyde.db")"; fi

t=corrupt_migrate_rejected; newtmp
mkdir -p "$STUB_S3_DIR/migrate"; echo "not a database" > "$STUB_S3_DIR/migrate/clyde.db"
bash "$REPO/deploy/ensure-db.sh" bkt "$T/data/clyde.db" >/dev/null 2>&1; rc=$?
if [[ $rc -ne 0 && ! -e "$T/data/clyde.db" ]]; then pass $t; else fail $t "rc=$rc exists=$([[ -e $T/data/clyde.db ]] && echo y)"; fi

t=restore_consumes_migrate_object; newtmp
mkdir -p "$STUB_S3_DIR/migrate"; mkdb "$STUB_S3_DIR/migrate/clyde.db" 3
bash "$REPO/deploy/ensure-db.sh" bkt "$T/data/clyde.db" >/dev/null 2>&1; rc=$?
if [[ $rc -eq 0 && ! -e "$STUB_S3_DIR/migrate/clyde.db" ]] && ls "$STUB_S3_DIR/migrate/" | grep -q '^restored-.*\.db$'; then pass $t; else fail $t "rc=$rc migrate=$(ls "$STUB_S3_DIR/migrate/")"; fi

# ---------------------------------------------------------------- db-report.sh
t=db_report_lists_tables; newtmp
mkdb "$T/x.db" 2
out="$(bash "$REPO/deploy/db-report.sh" "$T/x.db")"; rc=$?
expected=$'integrity: ok\ntable: messages rows: 2\ntable: personas rows: 0'
if [[ $rc -eq 0 && "$out" == "$expected" ]]; then pass $t; else fail $t "rc=$rc out=$out"; fi

# ---------------------------------------------------------------- fetch-env.sh
t=fetch_env_quoting; newtmp
export STUB_PARAMS='/clyde/config/ANTHROPIC_API_KEY\tsk-a$b c\n/clyde/config/BAD\tit'"'"'s\n'
bash "$REPO/deploy/fetch-env.sh" "$T/.env" >"$T/stdout" 2>"$T/stderr"; rc=$?
mode="$(stat -f %Lp "$T/.env" 2>/dev/null || stat -c %a "$T/.env" 2>/dev/null)"
ok=1
grep -qxF "ANTHROPIC_API_KEY='sk-a\$b c'" "$T/.env" || ok=0
grep -q '^BAD=' "$T/.env" && ok=0
grep -q '/clyde/config/BAD' "$T/stderr" || ok=0
grep -q "it's" "$T/stderr" && ok=0
[[ -s "$T/stdout" ]] && ok=0
[[ "$mode" == 600 ]] || ok=0
grep -qxF "DATABASE_PATH='/opt/clyde/data/clyde.db'" "$T/.env" || ok=0
grep -qxF "MAX_HISTORY_MESSAGES='50'" "$T/.env" || ok=0
if [[ $rc -eq 0 && $ok -eq 1 ]]; then pass $t; else fail $t "rc=$rc mode=$mode env=$(cut -d= -f1 "$T/.env" 2>/dev/null | tr '\n' ' ') stderr=$(cat "$T/stderr")"; fi
unset STUB_PARAMS

t=fetch_env_ssm_value_overrides_default; newtmp
export STUB_PARAMS='/clyde/config/MAX_HISTORY_MESSAGES\t80\n'
bash "$REPO/deploy/fetch-env.sh" "$T/.env" >/dev/null 2>&1; rc=$?
if [[ $rc -eq 0 && "$(grep -c '^MAX_HISTORY_MESSAGES=' "$T/.env")" == 1 ]] && grep -qxF "MAX_HISTORY_MESSAGES='80'" "$T/.env"; then pass $t; else fail $t "rc=$rc env=$(cat "$T/.env" 2>/dev/null)"; fi
unset STUB_PARAMS

t=fetch_env_skips_backslash_and_interpolation; newtmp
export STUB_PARAMS='/clyde/config/A\tpre${X}post\n/clyde/config/B\tend\\\\\n/clyde/config/C\tfine\n'
bash "$REPO/deploy/fetch-env.sh" "$T/.env" >/dev/null 2>"$T/stderr"; rc=$?
if [[ $rc -eq 0 ]] && ! grep -q '^A=' "$T/.env" && ! grep -q '^B=' "$T/.env" && grep -qxF "C='fine'" "$T/.env" \
   && grep -q /clyde/config/A "$T/stderr" && grep -q /clyde/config/B "$T/stderr"; then pass $t; else fail $t "rc=$rc env=$(cut -d= -f1 "$T/.env" | tr '\n' ' ')"; fi
unset STUB_PARAMS

t=bot_unit_refuses_to_start_without_db
if grep -qx 'ConditionPathExists=/opt/clyde/data/clyde.db' "$REPO/deploy/systemd/clyde-bot.service"; then pass $t; else fail $t "no ConditionPathExists"; fi

[[ -f "$HERE/run-remote.sh" ]] && . "$HERE/run-remote.sh"

if [[ $FAILS -gt 0 ]]; then echo "$FAILS failed"; exit 1; fi
echo "all passed"
