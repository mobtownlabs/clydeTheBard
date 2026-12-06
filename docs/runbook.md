# Clyde — setup and operations

Clyde runs on one small EC2 server built by the CDK stack in `infra/`. GitHub Actions deploys
every green push to `main` (and manual runs) by uploading the commit to S3 and running
`deploy/remote-deploy.sh` on the server through AWS Systems Manager. There is no SSH; for a
shell, use **Systems Manager → Session Manager** in the AWS console.

Settings and secrets live in AWS Parameter Store under `/clyde/config/`. Every deploy rebuilds
the server's `.env` from them.

| Parameter | Type | Notes |
|---|---|---|
| `/clyde/config/ANTHROPIC_API_KEY` | SecureString | Clyde's own key |
| `/clyde/config/DISCORD_BOT_TOKEN` | SecureString | |
| `/clyde/config/CLAUDE_MODEL` | String | e.g. `claude-sonnet-5-5` |
| `/clyde/config/MAX_HISTORY_MESSAGES` | String | optional, default 50 |

Values must not contain a single quote (`'`); such a value is skipped and named in the deploy log.

## Day to day

- **Deploy:** merge to `main`. CI runs, then Deploy. Each run is listed under Actions → Deploy,
  tied to its commit. The log ends with `Deployed <sha>`.
- **Deploy by hand / roll back:** Actions → Deploy → Run workflow. Leave `ref` empty for the
  latest `main`, or paste an older commit SHA from `main` to roll back.
- **Change a setting or rotate a key:**
  ```bash
  read -s -p "New value: " K && echo && \
  aws ssm put-parameter --region us-east-1 --type SecureString --overwrite \
    --name /clyde/config/ANTHROPIC_API_KEY --value "$K" && unset K
  ```
  then run Deploy by hand (no code change needed).
- **Logs:** in a Session Manager shell, `sudo journalctl -u clyde-bot -f`.
- **Restart:** `sudo systemctl restart clyde-bot`.
- **Backups:** nightly at 04:00 UTC to `s3://<bucket>/backups/clyde-<date>.db`, kept 120 days.
  Check: `sudo systemctl list-timers clyde-backup.timer`.
- **Restore a backup:** in a Session Manager shell,
  ```bash
  sudo systemctl stop clyde-bot
  sudo -u clyde mv /opt/clyde/data/clyde.db /opt/clyde/data/clyde.db.before-restore
  aws s3 cp s3://<bucket>/backups/clyde-<date>.db s3://<bucket>/migrate/clyde.db
  ```
  then run Deploy by hand: it restores `migrate/clyde.db` only because no database exists, checks
  it, and prints its row counts. Delete `migrate/clyde.db` afterwards.

Deploys never overwrite an existing database and refuse to start the bot if there is none.

## One-time setup

Run from a terminal with AWS credentials for account 524320491540.

1. Store the parameters in the table above (`put-parameter`, as in "Change a setting").
2. Build the infrastructure:
   ```bash
   cd infra && npm ci && npx cdk deploy
   ```
   Note the outputs `InstanceId`, `Bucket`, `DeployRoleArn`.
3. In GitHub: Settings → Secrets and variables → Actions → Variables, add `AWS_REGION`
   (`us-east-1`), `INSTANCE_ID` and `DATA_BUCKET`. Add `DEPLOY_ROLE_ARN` **last** — Deploy stays
   off until it is set. On a brand-new install with no data, put an empty database at
   `migrate/clyde.db` (`sqlite3 empty.db 'select 1'`), or the first deploy will refuse to start.

## Cutover from the old hand-built server (done once)

Goal: move every row of the live database with nothing lost. Old server: `i-016a3139171880681`,
app in `/opt/clydeTheBard`. Commands below run from the repo on the laptop, with
`OLD="ssh -i clyde-bot-key.pem ec2-user@$(cat .instance_ip)"`. If `sqlite3` is missing there,
`$OLD sudo dnf install -y sqlite` first.

0. **Survey (read-only):** list `/opt/clydeTheBard/data/`, look for any other files the bot wrote,
   and record per-table row counts:
   ```bash
   $OLD 'ls -la /opt/clydeTheBard /opt/clydeTheBard/data'
   $OLD 'sudo bash -s /opt/clydeTheBard/data/clyde.db' < deploy/db-report.sh
   ```
1. One-time setup steps 1–3 above, **without** `DEPLOY_ROLE_ARN`. Confirm the new server shows
   as Online in Systems Manager → Fleet Manager.
2. Snapshot the old server's disk:
   `aws ec2 create-snapshot --volume-id <root volume> --description clyde-pre-migration`,
   wait until `completed`.
3. On the old server, stop the bot for good and take a consistent copy:
   ```bash
   $OLD 'sudo systemctl disable --now clyde-bot'
   $OLD 'sudo sqlite3 /opt/clydeTheBard/data/clyde.db ".backup /tmp/clyde-migrate.db" && sudo chmod 644 /tmp/clyde-migrate.db'
   $OLD 'sudo bash -s /tmp/clyde-migrate.db' < deploy/db-report.sh   # keep this output
   $OLD 'sha256sum /tmp/clyde-migrate.db'
   ```
   Copy it to the laptop with `scp`, check the SHA-256 matches, then
   `aws s3 cp clyde-migrate.db s3://<bucket>/migrate/clyde.db`.
4. Set `DEPLOY_ROLE_ARN`, then Actions → Deploy → Run workflow.
5. **Verify:** the row counts in the deploy log match step 3 exactly, and Clyde answers in
   Discord and remembers people. If anything is off: in a Session Manager shell on the new server
   `sudo systemctl stop clyde-bot`, then on the old server `sudo systemctl enable --now clyde-bot`.
6. Stop (don't terminate) the old server. Revoke the old Anthropic key. After the first nightly
   backup appears, delete `migrate/clyde.db`.
7. After 7 days, terminate `i-016a3139171880681`, delete security group `clyde-bot-sg` and key pair
   `clyde-bot-key`, delete `deploy.sh`, `update.sh`, `.instance_*` and the `.pem`. Delete the
   snapshot 30 days after that.
