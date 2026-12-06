# Clyde deployment pipeline — design

## Intent

Today Clyde is deployed by hand: `deploy.sh` built an EC2 instance from a laptop, and `update.sh`
tars the code over SSH. Nothing records what was deployed or when, secrets live in a `.env` that
`update.sh` never touches (so a key or model change means SSHing in), and port 22 is open to the
internet. The owner wants deployments controlled and tracked, done the same way as their HealthSync
project (`mobtownlabs/healthsync`), with no one-off command-line steps.

## Goals

- Every push to `main` that passes CI deploys automatically; Deploy can also be run by hand.
  Each deploy is a GitHub Actions run tied to a commit.
- Secrets and settings live in AWS SSM Parameter Store under `/clyde/config/`; the server's `.env`
  is rebuilt from them on every deploy.
- Infrastructure is code (CDK), like HealthSync.
- No SSH. Shell access via SSM Session Manager.
- Rollback = re-run Deploy on an older commit (or repoint `current` to a kept release).
- Conversation history (SQLite) survives the move and is backed up.

## Non-goals

- Docker. Clyde is a single Python process; it runs as a systemd service in a virtualenv.
- Tests beyond lint/compile (the repo has none today).
- Multiple environments (staging/prod).

## Anti-goals

- Two Clyde processes connected at once (both would reply to every message) — old bot must be
  stopped before the new one starts.
- Losing the existing conversation/persona database.
- Secrets in the repo, in workflow logs (repo is public), or in shell history.
- Sharing HealthSync's resources: Clyde gets its own key, roles, and parameter path.

## Constraints and facts

- AWS account 524320491540, `us-east-1`. A GitHub OIDC provider already exists, so the stack
  imports it instead of creating one.
- Repo `mobtownlabs/clydeTheBard` (public); immutable OIDC subject
  `mobtownlabs@213970/clydeTheBard@1088342263`.
- Discord connects outbound via the gateway; the bot listens on no port. The server needs **no
  inbound rules** and no fixed IP — a new server needs no Discord-side change.
- Old server: `i-016a3139171880681` (t3.micro, Amazon Linux 2023, no IAM role, reachable only by
  SSH with `clyde-bot-key.pem`). App at `/opt/clydeTheBard`, DB at `/opt/clydeTheBard/data/clyde.db`,
  service `clyde-bot`.
- The DB schema is created by `Database.init_db()` with `CREATE TABLE IF NOT EXISTS`, so an empty
  or copied DB both work.
- Secrets already stored by the owner: `/clyde/config/ANTHROPIC_API_KEY` (SecureString),
  `/clyde/config/DISCORD_BOT_TOKEN` (SecureString), `/clyde/config/CLAUDE_MODEL` (String).

## Approaches considered

1. **Mirror HealthSync fully, new server (chosen).** CDK stack creates instance + role + bucket +
   deploy role; GitHub Actions deploys via S3 + SSM Run Command; old server retired after a
   one-time DB copy. Everything tracked in code; closes SSH. Cost: one short cutover.
2. **Pipeline only, keep the existing server.** Attach a role by hand, reuse the workflow. Faster,
   but the server stays hand-built and untracked with SSH open.
3. **Keep SSH-based deploys from Actions** (pem + IP as GitHub secrets). Least AWS work, but needs
   port 22 open to GitHub's changing IPs and puts a server key in GitHub. Rejected.

The owner chose 1, and asked to use AWS-stored secrets (Parameter Store, as HealthSync does).

## Design

### Infrastructure — `infra/` (CDK, TypeScript), modeled on `healthsync/infra`

Stack `Clyde`:

- VPC: 1 AZ, public subnet only, no NAT.
- S3 bucket (S3-managed encryption, block public access, SSL only, versioned, RETAIN):
  `deploy/` expires after 30 days, `backups/` after 120 days.
- Security group: **no ingress**, all outbound.
- Instance role: `AmazonSSMManagedInstanceCore`; read `/clyde/*` parameters (`GetParameter(s)`,
  `GetParametersByPath`); `kms:Decrypt` via SSM; read/write the bucket.
- Instance: `t4g.micro` (arm64), Amazon Linux 2023 **pinned** (`cachedInContext: true`, so a new
  AMI release can never make a later `cdk deploy` replace the instance and wipe its disk), IMDSv2
  required, 8 GB encrypted gp3, termination protection on.
  User data: install `python3.11`, create user `clyde`, create `/opt/clyde/{releases,data}`.
- No Elastic IP (not needed).
- GitHub deploy role `clyde-github-deploy`: trust limited to `repo:<repo>:ref:refs/heads/main`
  (both subject forms); may put to `s3://<bucket>/deploy/*`, `ssm:SendCommand` on this instance
  with `AWS-RunShellScript`, and read command invocations.
- Outputs: `InstanceId`, `Bucket`, `DeployRoleArn`.
- `cdk.json` context: `githubRepo`, `githubBranch=main`, `githubImmutableRepo`,
  `createGithubOidcProvider=false`.

### On the server — `deploy/`

- `fetch-env.sh`: writes `.env` (mode 600, owned by `clyde`) from `/clyde/config/*`, keeping
  parameter names as-is, adding `DATABASE_PATH=/opt/clyde/data/clyde.db` and
  `MAX_HISTORY_MESSAGES=50` unless set in SSM. Same quoting rules as HealthSync's.
- `remote-deploy.sh <bucket> <sha>`:
  1. Download and unpack the release into `/opt/clyde/releases/<sha>`.
  2. Create a venv in the release and `pip install -r requirements.txt`. If this fails, stop —
     the running release is untouched.
  3. If `/opt/clyde/data/clyde.db` doesn't exist: restore from `s3://<bucket>/migrate/clyde.db` if
     present; **otherwise fail the deploy** with a message saying how to restore (copy the wanted
     file from `backups/` to `migrate/clyde.db` and re-run). The bot never starts against a
     missing database, so it can't silently create an empty one. An existing DB is never
     overwritten. After any restore, run `PRAGMA integrity_check` and print per-table row counts.
  4. Write `.env` with `fetch-env.sh`.
  5. Repoint `/opt/clyde/current`, install `clyde-bot.service` and the backup timer, restart.
  6. Wait ~15 s and fail the deploy if the service isn't `active`.
  7. Keep the five newest releases.
- `systemd/clyde-bot.service`: runs `current/.venv/bin/python -u current/bot.py` as `clyde`,
  `EnvironmentFile` not needed (bot loads `.env` from its working dir via python-dotenv),
  `Restart=always`.
- `backup.sh` + `clyde-backup.timer`: nightly `sqlite3 .backup` copy to
  `s3://<bucket>/backups/clyde-<date>.db`.

### GitHub Actions — `.github/workflows/`

- `ci.yml` (PRs and pushes to `main`): Python 3.11, `pip install -r requirements.txt ruff`,
  `ruff check .` (lenient rule set), `python -m py_compile *.py`; and in `infra/`:
  `npm ci`, `tsc --noEmit`, `cdk synth -q`.
- `deploy.yml`: same shape as HealthSync's — on CI success on `main` or manual dispatch;
  `concurrency: deploy`; OIDC role from repo variable `DEPLOY_ROLE_ARN`; `git archive` the commit
  to `s3://<bucket>/deploy/clyde-<sha>.tgz`; SSM `send-command` runs `remote-deploy.sh`; poll and
  print the tail of output; fail on non-success. Manual runs take an optional `ref` input (a
  commit SHA on `main`) for rollback; default is the tip of `main`. The script prints only
  status, row counts and errors — never `.env` contents or parameter values (the repo and its
  Actions logs are public). Repo variables: `AWS_REGION`, `DEPLOY_ROLE_ARN`,
  `INSTANCE_ID`, `DATA_BUCKET`. No GitHub secrets.

### Cutover (one time, documented in `docs/runbook.md`)

The owner has active users; **no data may be lost**. All of Clyde's state is the SQLite database
(messages, user profiles, personas, channel state, group memories, channel-persona mappings), in
`/opt/clydeTheBard/data/`. The migration copies the whole database, verifies it, and keeps the old
server recoverable until the owner is satisfied.

0. **Survey (read-only, before cutover day):** SSH in and list everything under
   `/opt/clydeTheBard/data/` (including any `-wal`/`-journal` files and `.backup` copies), record
   per-table row counts, and confirm nothing else on the server holds state (e.g. files written
   outside `data/`). Anything found beyond `clyde.db` is added to the migration.
1. Commit the pending model update (`bot.py`, `requirements.txt`, `.env.example`). `cdk deploy`
   the stack. Set `AWS_REGION`, `INSTANCE_ID`, `DATA_BUCKET` — but **not yet `DEPLOY_ROLE_ARN`**,
   so no push can trigger a deploy while the old bot is running.
2. **Snapshot the old server's EBS volume** — a full safety copy of everything on it, regardless of
   what the survey found.
3. Stop **and disable** the old bot (`systemctl disable --now clyde-bot`, so a reboot can't bring
   it back) so nothing writes during the copy. Make a
   consistent copy on the server with `sqlite3 clyde.db ".backup /tmp/clyde-migrate.db"`, run
   `PRAGMA integrity_check`, record per-table row counts, and copy it to the laptop (scp) along
   with a SHA-256. Upload to `s3://<bucket>/migrate/clyde.db`.
4. Set `DEPLOY_ROLE_ARN`, then run Deploy by hand. It restores the DB (step 3 of `remote-deploy.sh`), and before starting the
   bot runs `PRAGMA integrity_check` and prints per-table row counts in the deploy log.
5. **Verify:** row counts in the deploy log match step 3 exactly, and Clyde replies in Discord
   with memory of earlier conversations (e.g. a user profile or persona it already knew).
   If anything mismatches: stop the new bot, re-enable and start the old one (`systemctl enable --now clyde-bot`) —
   back to the previous state in under a minute — and investigate.
6. **Keep the old server stopped, not terminated, for 7 days.** After that, and on the owner's
   go-ahead: terminate `i-016a3139171880681`, delete `clyde-bot-sg` and the `clyde-bot-key` key
   pair. Keep the EBS snapshot 30 days more. Revoke the old Anthropic key once the new bot is
   confirmed. Delete `migrate/clyde.db` after the first nightly backup lands.
7. Remove `deploy.sh`, `update.sh`, and the `.instance_*`/pem references; update README.

Downtime: from step 3 until step 4 finishes, a few minutes. Messages sent in that window get no
reply (Discord doesn't queue them for the bot), but nothing stored is lost.

Safety rule for `remote-deploy.sh`: it only ever restores from `migrate/` when **no** database
exists on the new server; it never overwrites an existing database.

### Code changes in the app

None required beyond what's already done (model update). `bot.py` keeps reading `.env`, so local
development is unchanged.

## Calls made by Claude (owner to check)

- `t4g.micro` arm64 instead of t3.micro — cheaper; all deps are pure Python or have arm64 wheels.
- No Docker; systemd + venv.
- Nightly S3 backup of the DB (HealthSync has one; Clyde has none today).
- CI is lint + compile only.
- Pinned AMI and termination protection; deploys refuse to start without a database.
- Rollback via a `ref` input on manual Deploy runs.
- Leave the two unattached Elastic IPs alone (outside this change).

## Left to the builder

Exact ruff rule set, venv flags, user-data details, wording of the runbook.
