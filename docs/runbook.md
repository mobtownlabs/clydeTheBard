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

Values must not contain `'`, `\` or `${`: such a value is skipped and named (never shown) in the deploy log.

## Day to day

- **Deploy:** merge to `main`. CI runs, then Deploy. Each run is listed under Actions → Deploy,
  tied to its commit. The log ends with `Deployed <sha>`.
- **Deploy by hand / roll back:** Actions → Deploy → Run workflow. Leave `ref` empty for the
  latest `main`, or paste an older commit SHA from `main` to roll back.
- **Change a setting or rotate a key:**
  ```bash
  printf "New value: "; read -rs K; echo; \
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
  sudo mkdir -p /opt/clyde/data/before-restore
  sudo mv /opt/clyde/data/clyde.db* /opt/clyde/data/before-restore/
  aws s3 cp s3://<bucket>/backups/clyde-<date>.db s3://<bucket>/migrate/clyde.db
  ```
  then run Deploy by hand: it restores `migrate/clyde.db` only because no database exists, checks
  it, prints its row counts, and renames the S3 object to `migrate/restored-<time>.db` so it can
  never be restored again by accident. The bot can't start while the database is missing.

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
   off until it is set. (This branch must already be merged to `main`: Deploy only deploys `main`.) On a brand-new install with no data, put an empty database at
   `migrate/clyde.db` (`sqlite3 empty.db 'select 1'`), or the first deploy will refuse to start.

## Cutover from the old hand-built server (done once)

Goal: move every row of the live database with nothing lost. Old server: `i-016a3139171880681`,
app in `/opt/clydeTheBard`. Run these from the repo on the laptop (works in zsh and bash):

```bash
old() { ssh -i clyde-bot-key.pem "ec2-user@$(cat .instance_ip)" "$@"; }
```

The old server has Python 3.9 but no `sqlite3` tool, so the copy and the counts use Python's
built-in SQLite module (read-only for counts, the online-backup API for the copy):

```bash
cat > /tmp/dbreport.py <<'PY'
import sqlite3, sys
db = sqlite3.connect("file:%s?mode=ro" % sys.argv[1], uri=True)
print("integrity: " + db.execute("PRAGMA integrity_check").fetchone()[0])
for (t,) in db.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name"):
    print("table: %s rows: %d" % (t, db.execute('select count(*) from "%s"' % t).fetchone()[0]))
PY
```

0. **Survey (read-only):** everything the bot keeps, and the row counts to compare against later.
   ```bash
   old 'ls -la /opt/clydeTheBard /opt/clydeTheBard/data'
   old 'sudo find / -xdev -type f -newer /opt/clydeTheBard/bot.py \( -user clyde -o -path "/opt/clydeTheBard/*" \) 2>/dev/null | grep -v -e site-packages -e __pycache__ -e /.cache/'
   old 'sudo python3 - /opt/clydeTheBard/data/clyde.db' < /tmp/dbreport.py
   ```
   Anything found beyond `data/clyde.db` gets added to the move.
1. One-time setup steps 1–3 above, **without** `DEPLOY_ROLE_ARN` yet. Then, in a Session Manager
   shell on the new server, `cloud-init status` must say `done` and
   `python3.11 --version; id clyde` must both work.
2. **Rehearsal (old bot still running):** set `DEPLOY_ROLE_ARN` and run Deploy by hand with no
   `migrate/clyde.db` in the bucket. It must get through "Installing dependencies" and then **fail**
   at "Checking database" with "Refusing to start the bot". That proves GitHub → AWS → server →
   pip all work, and the new bot cannot start. Then **remove `DEPLOY_ROLE_ARN`** again.
3. Snapshot the old server's disk:
   ```bash
   VOL=$(aws ec2 describe-instances --instance-ids i-016a3139171880681 \
     --query 'Reservations[0].Instances[0].BlockDeviceMappings[0].Ebs.VolumeId' --output text)
   SNAP=$(aws ec2 create-snapshot --volume-id "$VOL" --description clyde-pre-migration \
     --query SnapshotId --output text)
   aws ec2 wait snapshot-completed --snapshot-ids "$SNAP" && echo "$SNAP done"
   ```
4. **Downtime starts.** Stop the old bot for good and take a consistent copy:
   ```bash
   old 'sudo systemctl disable --now clyde-bot'
   old "sudo python3 -c \"import sqlite3; s=sqlite3.connect('/opt/clydeTheBard/data/clyde.db'); d=sqlite3.connect('/tmp/clyde-migrate.db'); s.backup(d); d.close()\" && sudo chmod 644 /tmp/clyde-migrate.db"
   old 'sudo python3 - /tmp/clyde-migrate.db' < /tmp/dbreport.py | tee old-counts.txt
   old 'sha256sum /tmp/clyde-migrate.db'
   scp -i clyde-bot-key.pem "ec2-user@$(cat .instance_ip):/tmp/clyde-migrate.db" .
   shasum -a 256 clyde-migrate.db        # must match the line above
   aws s3 cp clyde-migrate.db "s3://<bucket>/migrate/clyde.db"
   ```
5. Set `DEPLOY_ROLE_ARN`, then Actions → Deploy → Run workflow.
6. **Verify:** the `integrity:` and `table:` lines in the deploy log match `old-counts.txt`
   exactly, and Clyde answers in Discord and remembers people.
   **If anything is off, roll back completely** before investigating:
   - remove `DEPLOY_ROLE_ARN` (so no push can start the new bot);
   - new server, Session Manager shell:
     `sudo systemctl disable --now clyde-bot && sudo mkdir -p /opt/clyde/data/failed && sudo mv /opt/clyde/data/clyde.db* /opt/clyde/data/failed/`
     (the next attempt then restores fresh instead of keeping this copy);
   - old server: `old 'sudo systemctl enable --now clyde-bot'`.
   To retry, start again at step 4.
7. Once verified: stop (don't terminate) the old server —
   `aws ec2 stop-instances --instance-ids i-016a3139171880681`. Its public IP changes when stopped,
   so if you ever need it back, start it and update `.instance_ip` from
   `aws ec2 describe-instances`. Revoke the old Anthropic key. Delete the local `clyde-migrate.db`.
8. After 7 days, if all is well: terminate `i-016a3139171880681`, delete security group
   `clyde-bot-sg` and key pair `clyde-bot-key`, delete `deploy.sh`, `update.sh`, `.instance_*`
   and the `.pem`. Delete the snapshot 30 days after that.
