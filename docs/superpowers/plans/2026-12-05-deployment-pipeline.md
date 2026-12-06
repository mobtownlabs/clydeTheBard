# Clyde Deployment Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the hand-run `deploy.sh`/`update.sh` with a CDK-built server and a GitHub Actions pipeline (OIDC → S3 → SSM Run Command), then move Clyde's live database to it with zero data loss.

**Architecture:** CDK stack `Clyde` creates a no-ingress arm64 instance, bucket and deploy role. GitHub Actions uploads a `git archive` to S3 and runs `deploy/remote-deploy.sh` on the instance via SSM; the script builds a venv per release under `/opt/clyde/releases/<sha>`, guarantees a database exists (restore-once, never overwrite, never create empty), rebuilds `.env` from Parameter Store, and restarts the systemd service.

**Tech Stack:** AWS CDK v2 (TypeScript), GitHub Actions, bash, systemd, SQLite, Python 3.11.

**Spec:** `docs/superpowers/specs/2026-12-05-deployment-pipeline-design.md`

## Global Constraints

- Region `us-east-1`, account 524320491540. Parameter path `/clyde/config/`.
- Repo `mobtownlabs/clydeTheBard`, branch `main`; immutable subject `mobtownlabs@213970/clydeTheBard@1088342263`; `createGithubOidcProvider=false`.
- Server root `/opt/clyde` (`releases/`, `current` symlink, `data/clyde.db`); service user `clyde`; service `clyde-bot`.
- Bucket prefixes: `deploy/` (30-day expiry), `backups/` (120-day), `migrate/`.
- Deploy role name `clyde-github-deploy`. Repo variables: `AWS_REGION`, `DEPLOY_ROLE_ARN`, `INSTANCE_ID`, `DATA_BUCKET`. No GitHub secrets.
- Nothing printed by any deploy script may include `.env` contents or parameter values (public repo, public Actions logs).
- An existing database is never overwritten; the bot never starts without one.
- Every AWS action that changes the live system (Task 7) needs the owner's go-ahead at that step.

## Review Focus

- `migrate/clyde.db` missing on first deploy → deploy fails with restore instructions, no empty DB created (Task 3 test `no_db_no_migrate_fails`).
- DB already present and `migrate/clyde.db` still in S3 → existing DB untouched (Task 3 test `existing_db_never_overwritten`).
- Parameter value containing `'`, spaces or `$` → written literally or skipped with a name-only warning; value never echoed (Task 3 test `fetch_env_quoting`).
- pip install fails mid-deploy → `current` still points at the previous release and service is not restarted (Task 4: install before symlink; verified by ordering test `pip_failure_keeps_current`).
- Bot crashes on start → deploy reports failure, not success (Task 4 health check, `service_not_active_fails`).

---

### Task 1: Commit the model update and add CI

**Files:**
- Commit already-modified: `bot.py`, `requirements.txt`, `.env.example`, `deploy.sh`
- Create: `.github/workflows/ci.yml`, `ruff.toml`

- [ ] **Step 1:** Commit the pending model update alone: `git commit -am "Update to claude-sonnet-5-5 and anthropic SDK 2.x"` (stage only those four files).
- [ ] **Step 2:** Create `ruff.toml` with `select = ["E9", "F63", "F7", "F82", "F401"]` (syntax errors and undefined names; lenient, per spec).
- [ ] **Step 3:** Run `ruff check .` — Expected: passes; fix any real findings in the app code rather than widening ignores.
- [ ] **Step 4:** Create `ci.yml`: on `pull_request` and push to `main`; job `python` (Python 3.11, `pip install -r requirements.txt ruff`, `ruff check .`, `python -m py_compile *.py`, `bash tests/deploy/run.sh`); job `infra` (Node 22, `working-directory: infra`, `npm ci`, `npm test`). Name the workflow `CI` (Deploy keys off it). The `tests/deploy` and `infra` steps start passing as Tasks 2–4 land; until then guard each with `if: hashFiles('infra/package.json') != ''` / `hashFiles('tests/deploy/run.sh') != ''`.
- [ ] **Step 5:** Commit: `git commit -m "Add CI workflow"`.

### Task 2: CDK stack

**Files:**
- Create: `infra/package.json`, `infra/tsconfig.json`, `infra/cdk.json`, `infra/bin/clyde.ts`, `infra/lib/clyde-stack.ts`, `infra/test/clyde-stack.test.ts`

**Interfaces:**
- Produces: stack outputs `InstanceId`, `Bucket`, `DeployRoleArn`; instance role can read `/clyde/*` params and read/write the bucket.

Copy the shape of `mobtownlabs/healthsync` `infra/` (same package versions, `cdk.json` app line, bin file reading context). Differences: no Docker/Caddy/EIP/domain/params; `ClydeStackProps { githubRepo; githubBranch; githubImmutableRepo?; createGithubOidcProvider }`.

- [ ] **Step 1: Write the failing test** `infra/test/clyde-stack.test.ts`, run with `ts-node` (no jest), using `aws-cdk-lib/assertions` `Template.fromStack`:
  - security group has no `SecurityGroupIngress`
  - `AWS::EC2::Instance` has `InstanceType: "t4g.micro"`, `DisableApiTermination: true`, `MetadataOptions.HttpTokens: "required"`
  - an IAM role named `clyde-github-deploy` whose trust `token.actions.githubusercontent.com:sub` equals both `repo:mobtownlabs/clydeTheBard:ref:refs/heads/main` and `repo:mobtownlabs@213970/clydeTheBard@1088342263:ref:refs/heads/main`
  - no `AWS::IAM::OIDCProvider` resource (imported, not created)
  - bucket lifecycle has `deploy/` 30 days and `backups/` 120 days
  - outputs `InstanceId`, `Bucket`, `DeployRoleArn` exist
  - `package.json` scripts: `"test": "tsc --noEmit && ts-node test/clyde-stack.test.ts && cdk synth -q"`
- [ ] **Step 2:** `cd infra && npm install && npm test` — Expected: FAIL (stack missing).
- [ ] **Step 3: Implement `ClydeStack`** per spec § Infrastructure. Machine image: `ec2.MachineImage.latestAmazonLinux2023({ cpuType: ARM_64, cachedInContext: true })` (commit the resulting `cdk.context.json`). User data: `dnf install -y python3.11 sqlite`, `useradd --system --create-home clyde`, `mkdir -p /opt/clyde/releases /opt/clyde/data`, `chown -R clyde:clyde /opt/clyde`. Instance role params ARN `parameter/clyde/*`, actions `GetParameter(s)`, `GetParametersByPath` only (no Put); `kms:Decrypt` with `kms:ViaService` condition. Deploy role: `bucket.grantPut(deployRole, "deploy/*")`, `ssm:SendCommand` on the instance + `AWS-RunShellScript`, `ssm:GetCommandInvocation`/`ListCommandInvocations` on `*`.
- [ ] **Step 4:** `npm test` — Expected: PASS. Don't run `cdk deploy` here (Task 7).
- [ ] **Step 5:** Commit `infra/` (exclude `node_modules`, `cdk.out` via `infra/.gitignore`).

### Task 3: Database guard, DB report and env fetch scripts

**Files:**
- Create: `deploy/ensure-db.sh`, `deploy/db-report.sh`, `deploy/fetch-env.sh`
- Test: `tests/deploy/run.sh`, `tests/deploy/stubs/aws` (fake `aws` on `PATH`)

**Interfaces:**
- `ensure-db.sh <bucket> <db_path>` — exit 0 if DB exists (untouched) or was restored from `s3://<bucket>/migrate/clyde.db`; exit 1 with restore instructions otherwise. After a restore, calls `db-report.sh`.
- `db-report.sh <db_path>` — prints `integrity: ok` (exits 1 otherwise) then one `table: <name> rows: <n>` line per table, sorted by name.
- `fetch-env.sh <out_path>` — same contract as HealthSync's, path `/clyde/config/`, names kept as-is, appends `DATABASE_PATH='/opt/clyde/data/clyde.db'` and `MAX_HISTORY_MESSAGES='50'` unless already provided; mode 600. Region from `AWS_REGION` (default `us-east-1`).

The `aws` stub serves `s3 cp s3://.../migrate/clyde.db <dest>` from `$STUB_S3_DIR/migrate/clyde.db` (exit 1 if absent) and `ssm get-parameters-by-path` from `$STUB_PARAMS` (tab-separated lines).

- [ ] **Step 1: Write failing tests** in `tests/deploy/run.sh` (plain bash, prints PASS/FAIL per case, exits non-zero on any failure):
  - `no_db_no_migrate_fails`: empty dirs → exit 1, output contains `migrate/clyde.db`, DB path still doesn't exist.
  - `restore_from_migrate`: stub has a sqlite DB with 3 rows in `messages` → exit 0, DB exists, output contains `integrity: ok` and `table: messages rows: 3`.
  - `existing_db_never_overwritten`: local DB with 5 rows and stub migrate DB with 3 → exit 0, local still has 5 rows (compare sha256 before/after).
  - `fetch_env_quoting`: params `/clyde/config/ANTHROPIC_API_KEY\tsk-a$b c`, `/clyde/config/BAD\tit's` → file contains `ANTHROPIC_API_KEY='sk-a$b c'`, has no `BAD=`, stderr mentions `/clyde/config/BAD` but not `it's`; stdout empty; file mode 600; contains `DATABASE_PATH='/opt/clyde/data/clyde.db'`.
- [ ] **Step 2:** `bash tests/deploy/run.sh` — Expected: FAIL (scripts missing).
- [ ] **Step 3:** Implement the three scripts (`set -euo pipefail`; table list via `sqlite3 "$db" "select name from sqlite_master where type='table' order by name"`).
- [ ] **Step 4:** `bash tests/deploy/run.sh` — Expected: all PASS.
- [ ] **Step 5:** Commit.

### Task 4: remote-deploy, systemd units and backups

**Files:**
- Create: `deploy/remote-deploy.sh`, `deploy/backup.sh`, `deploy/systemd/clyde-bot.service`, `deploy/systemd/clyde-backup.service`, `deploy/systemd/clyde-backup.timer`
- Test: extend `tests/deploy/run.sh` (stubs for `systemctl`, `pip` via `CLYDE_PIP` override, `chown`)

**Interfaces:**
- Consumes: Task 3 scripts.
- `remote-deploy.sh <bucket> <sha>` — env overrides for tests: `CLYDE_ROOT` (default `/opt/clyde`), `CLYDE_PIP` (default `<release>/.venv/bin/pip`). Order (spec § On the server): unpack → venv + `pip install -r requirements.txt` → `ensure-db.sh` → `fetch-env.sh <release>/.env` → `chown -R clyde:clyde` → repoint `current` → install units, `daemon-reload`, `enable --now clyde-backup.timer`, `restart clyde-bot` → sleep 15, `systemctl is-active --quiet clyde-bot` else print last 30 journal lines and exit 1 → keep 5 newest releases → print `Deployed <sha>`.
- `backup.sh <bucket>` — `sqlite3 data/clyde.db ".backup /tmp/clyde-backup.db"` then `aws s3 cp` to `backups/clyde-$(date -u +%F).db`.
- `clyde-bot.service`: `User=clyde`, `WorkingDirectory=/opt/clyde/current`, `ExecStart=/opt/clyde/current/.venv/bin/python -u bot.py`, `Restart=always`, `RestartSec=10`, `Environment=PYTHONUNBUFFERED=1`. Backup timer: `OnCalendar=*-*-* 04:00:00 UTC`, `Persistent=true`; backup service reads bucket from `/opt/clyde/current/.deploy-bucket` written by `remote-deploy.sh`.

- [ ] **Step 1: Write failing tests:**
  - `pip_failure_keeps_current`: `current` → `releases/old`; `CLYDE_PIP` stub exits 1 → script exits non-zero, `current` still → `releases/old`, systemctl stub log has no `restart`.
  - `service_not_active_fails`: systemctl stub returns 3 for `is-active` → script exits 1, output has no `Deployed`.
  - `happy_path`: all stubs succeed, DB present → `current` → `releases/<sha>`, output ends `Deployed <sha>`, output contains no line from the generated `.env`.
  - `keeps_five_releases`: 7 pre-existing release dirs → 5 remain after deploy.
- [ ] **Step 2:** Run — Expected: new cases FAIL.
- [ ] **Step 3:** Implement scripts and units (the 15 s sleep honors `CLYDE_HEALTH_WAIT`, default 15, tests set 0).
- [ ] **Step 4:** Run — Expected: all PASS.
- [ ] **Step 5:** Commit.

### Task 5: Deploy workflow

**Files:**
- Create: `.github/workflows/deploy.yml`

Copy HealthSync's `deploy.yml` with these changes: artifact `deploy/clyde-<sha>.tgz`; remote command extracts `deploy/` (not just one file, since `remote-deploy.sh` calls siblings) and runs `bash /tmp/clyde/deploy/remote-deploy.sh <bucket> <sha>`; `workflow_dispatch` input `ref` (optional, description "Commit SHA on main to deploy (rollback)"); `SHA` resolves `inputs.ref || workflow_run.head_sha || github.sha`; add a step that fails unless `git merge-base --is-ancestor $SHA origin/main` (checkout with `fetch-depth: 0`); `--comment "clyde ${SHA}"`.

- [ ] **Step 1:** Write the workflow.
- [ ] **Step 2:** Validate: `npx --yes @action-validator/cli .github/workflows/deploy.yml .github/workflows/ci.yml` — Expected: no errors.
- [ ] **Step 3:** Commit, then push branch and open PR; CI must be green.

### Task 6: Runbook and README

**Files:**
- Create: `docs/runbook.md`; Modify: `README.md` (deployment section), `.env.example` (comment that the server reads Parameter Store)

- [ ] **Step 1:** Write `docs/runbook.md`: one-time setup (params already stored, `cdk deploy`, repo variables), cutover (spec § Cutover verbatim as numbered commands), day to day (deploy, rollback via `ref`, rotate key with `put-parameter --overwrite` + re-run Deploy, logs via Session Manager `journalctl -u clyde-bot -f`, restore from `backups/` via `migrate/`).
- [ ] **Step 2:** Replace README's deploy instructions with a pointer to the runbook.
- [ ] **Step 3:** Commit; merge the PR after owner review (merge doesn't deploy: `DEPLOY_ROLE_ARN` is unset).

### Task 7: Cutover (operational, with the owner)

Each **Checkpoint** waits for the owner's go-ahead.

- [ ] **Step 1: Survey (read-only).** SSH to the old server: `ls -la /opt/clydeTheBard /opt/clydeTheBard/data`, `sudo find / -xdev -newer /opt/clydeTheBard/bot.py -type f -user clyde 2>/dev/null | grep -v -e /proc -e .cache -e site-packages`, and per-table row counts with `db-report.sh` logic. Report findings. **Checkpoint.**
- [ ] **Step 2:** Confirm `/clyde/config/{ANTHROPIC_API_KEY,DISCORD_BOT_TOKEN,CLAUDE_MODEL}` exist (names only). `cd infra && npx cdk deploy`. Set repo variables `AWS_REGION`, `INSTANCE_ID`, `DATA_BUCKET` (not `DEPLOY_ROLE_ARN`). Confirm instance is `Online` in `ssm describe-instance-information`.
- [ ] **Step 3:** Snapshot the old root volume (`aws ec2 create-snapshot`, tag `clyde-pre-migration`), wait for `completed`. **Checkpoint** (downtime starts next).
- [ ] **Step 4:** On old server: `systemctl disable --now clyde-bot`; `.backup` to `/tmp/clyde-migrate.db`; integrity + row counts; `sha256sum`. scp to laptop, verify sha256, `aws s3 cp` to `s3://<bucket>/migrate/clyde.db`.
- [ ] **Step 5:** Set `DEPLOY_ROLE_ARN`; run Deploy by hand (`gh workflow run Deploy`); watch it.
- [ ] **Step 6: Verify:** row counts in the deploy log equal Step 4's exactly; owner confirms Clyde replies in Discord and remembers prior context. On any mismatch: stop new service via SSM, `systemctl enable --now clyde-bot` on old server, investigate. **Checkpoint.**
- [ ] **Step 7:** Stop (not terminate) the old instance. Remind the owner to revoke the old Anthropic key. After first nightly backup appears in `backups/`, delete `migrate/clyde.db`.
- [ ] **Step 8 (≥7 days later, owner go-ahead):** terminate `i-016a3139171880681`, delete `clyde-bot-sg` and key pair `clyde-bot-key`; delete `deploy.sh`, `update.sh`, local `.instance_*` and `clyde-bot-key.pem`; commit. Snapshot deleted after 30 more days.
