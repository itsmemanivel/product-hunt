# Codex worker on the DigitalOcean Droplet

This guide is for the **Codex worker only**. Run these commands in an SSH session connected to the Droplet.

The Codex worker:

1. claims `codex` jobs from Supabase;
2. downloads source documents from R2;
3. invokes Codex CLI as the restricted `codexworker` account;
4. uploads the Codex report to R2;
5. marks the job `completed` or `failed` in Supabase.

The Docker collector is documented separately in [deployment.md](deployment.md).

## 1. Connect and confirm the bundle

Connect from Windows:

```powershell
ssh root@YOUR_DROPLET_ADDRESS
```

On the Droplet, confirm the bundle exists:

```bash
ls -lh /root/product-hunt-broker.tar.gz
```

If it is present, install it:

```bash
mkdir -p /opt/product-hunt
mv /root/product-hunt-broker.tar.gz /opt/product-hunt/product-hunt-broker.tar.gz
cd /opt/product-hunt
tar --no-same-owner -xzf product-hunt-broker.tar.gz
```

Verify the extracted files:

```bash
test -f /opt/product-hunt/cloud/codex_runner.py && echo "runner found"
test -f /opt/product-hunt/cloud/product-hunt-codex.service && echo "service file found"
test -f /opt/product-hunt/src/product_hunt/codex_worker.py && echo "worker module found"
```

## 2. Install the Python runtime

Run as `root`:

```bash
apt-get update
apt-get install -y python3-venv sudo bubblewrap time

useradd --system --create-home \
  --home-dir /var/lib/product-hunt \
  --shell /usr/sbin/nologin researchbroker 2>/dev/null || true

install -d -o root -g root -m 0755 /opt/product-hunt
install -d -o root -g root -m 0700 /etc/product-hunt
install -d -o researchbroker -g researchbroker -m 0700 /var/lib/product-hunt

cd /opt/product-hunt
chmod -R go-w cloud src
python3 -m venv venv
venv/bin/python -m pip install -r cloud/collector_requirements.txt
```

## 3. Verify Codex CLI

Codex must be installed and authenticated for the dedicated `codexworker` account:

```bash
sudo -iu codexworker bash -lc 'command -v codex && codex --version && codex login status'
```

Run a direct smoke test:

```bash
sudo -iu codexworker bash -lc 'cd /opt/product-hunt && codex exec --skip-git-repo-check --ephemeral --sandbox read-only --config approval_policy="never" "Reply with only: OK"'
```

Expected output includes:

```text
codex
OK
```

If `codex: command not found` appears, locate it:

```bash
sudo -iu codexworker bash -lc 'echo "$PATH"; command -v codex; find "$HOME" -type f -name codex -perm -111 2>/dev/null | head'
```

If the executable is under `/home/codexworker/.local/bin/codex`, test it explicitly:

```bash
sudo -iu codexworker bash -lc '/home/codexworker/.local/bin/codex --version'
```

## 4. Configure broker secrets

Create the root-only environment file:

```bash
touch /etc/product-hunt/broker.env
chmod 600 /etc/product-hunt/broker.env
nano /etc/product-hunt/broker.env
```

Required variable names:

```dotenv
DB_CONNECTION_STRING=
CLOUDFLARE_OBJECT_STORAGE_ENDPOINT=
CLOUDFLARE_OBJECT_STORAGE_BUCKET=
CLOUDFLARE_OBJECT_STORAGE_ACCESS_KEY_ID=
CLOUDFLARE_OBJECT_STORAGE_SECRET_ACCESS_KEY=
DISCORD_WEBHOOK_URL=
DISCORD_REPORT_URL_TTL_SECONDS=604800
WORKER_ID=codex-droplet
CODEX_BATCH_SIZE=25
CODEX_BATCH_BYTES=48000
CODEX_MIN_AVAILABLE_MIB=350
CODEX_MODEL=gpt-6.3-astra
```

Do not print this file. URL-encode special characters in the database password.

## 5. Install the systemd service

Validate and install the restricted sudo rule:

```bash
visudo -cf /opt/product-hunt/cloud/product-hunt-codex.sudoers
install -o root -g root -m 0440 \
  /opt/product-hunt/cloud/product-hunt-codex.sudoers \
  /etc/sudoers.d/product-hunt-codex
```

Install the service and timer:

```bash
install -m 0644 \
  /opt/product-hunt/cloud/product-hunt-codex.service \
  /opt/product-hunt/cloud/product-hunt-codex.timer \
  /etc/systemd/system/

systemctl daemon-reload
systemctl enable product-hunt-codex.timer
```

## 6. Run a safe benchmark

The benchmark does not claim a real job, publish an R2 report, or send Discord.

Replace the run ID with an existing run:

```bash
RUN_ID=YOUR_EXISTING_RUN_ID

systemd-run --wait --pipe --collect --uid=researchbroker \
  --working-directory=/opt/product-hunt \
  --property=EnvironmentFile=/etc/product-hunt/broker.env \
  --property=MemoryHigh=320M --property=MemoryMax=400M \
  --setenv=PYTHONPATH=/opt/product-hunt/src \
  --setenv=PRODUCT_HUNT_DATA_DIR=/var/lib/product-hunt \
  /opt/product-hunt/venv/bin/python \
  -m product_hunt.codex_worker --benchmark "$RUN_ID"
```

Success looks like:

```text
Benchmark: documents=... tokens=... opportunities=...
Finished with result: success
```

Find the benchmark unit name from the command output, then inspect it:

```bash
journalctl -u run-UNIT_NAME.service -n 100 --no-pager
```

## 7. Start or stop the Codex worker

Start one real processing cycle manually:

```bash
systemctl start product-hunt-codex.service
```

Enable continuous timer-based processing:

```bash
systemctl enable --now product-hunt-codex.timer
```

Check the timer:

```bash
systemctl status product-hunt-codex.timer --no-pager
systemctl list-timers product-hunt-codex.timer --no-pager
```

Stop future cycles:

```bash
systemctl disable --now product-hunt-codex.timer
```

Stopping the timer prevents new cycles. It does not forcibly terminate a cycle already running.

## 8. Check Codex service logs

Show recent worker logs:

```bash
journalctl -u product-hunt-codex.service -n 100 --no-pager
```

Follow logs live:

```bash
journalctl -u product-hunt-codex.service -f
```

Check the latest service result and resource use:

```bash
systemctl show product-hunt-codex.service \
  -p ActiveState -p SubState -p Result \
  -p ExecMainStatus -p MemoryPeak -p CPUUsageNSec
```

List per-run logs:

```bash
find /var/lib/product-hunt/logs -maxdepth 1 -type f \
  -printf '%TY-%Tm-%Td %TH:%TM %p\n' | sort -r | head -20
```

Read one Codex run log:

```bash
cat /var/lib/product-hunt/logs/RUN_ID__codex.log
```

## 9. Check jobs in Supabase

Run this in the Supabase SQL Editor:

```sql
select
  job_id,
  run_id,
  engine,
  status,
  attempt_count,
  claimed_by,
  claimed_at,
  lease_expires_at,
  error,
  report_object_key,
  notification_status,
  updated_at
from jobs
order by updated_at desc
limit 30;
```

Check only Codex jobs:

```sql
select
  job_id,
  run_id,
  status,
  attempt_count,
  claimed_by,
  error,
  report_object_key,
  updated_at
from jobs
where engine = 'codex'
order by updated_at desc
limit 20;
```

Check jobs currently running:

```sql
select job_id, run_id, engine, claimed_by, claimed_at, lease_expires_at
from jobs
where status = 'running'
order by claimed_at;
```

Check failed Codex jobs:

```sql
select job_id, run_id, attempt_count, error, updated_at
from jobs
where engine = 'codex' and status = 'failed'
order by updated_at desc;
```

A successful dual-engine run should eventually contain:

```text
ollama      completed
codex       completed
comparison  completed
```

## 10. Check resource usage

The Droplet has limited memory:

```bash
free -h
df -h /
docker stats --no-stream
ps -eo pid,comm,rss,%mem --sort=-rss | head -20
```

The Codex worker is intentionally capped by systemd during benchmark and service execution. If memory is low, do not increase concurrency; lower the batch size instead.

## 11. Troubleshooting

### Benchmark returns `ValueError`

First inspect the transient unit:

```bash
journalctl -u run-UNIT_NAME.service -n 100 --no-pager
```

Then verify the run exists in Supabase and contains source documents in R2.

### Codex is not found

```bash
sudo -iu codexworker bash -lc 'command -v codex && codex --version'
```

The CLI must be installed for `codexworker`, not only for `root`.

### Codex job remains pending

Check:

```bash
systemctl status product-hunt-codex.timer --no-pager
journalctl -u product-hunt-codex.service -n 100 --no-pager
```

Also check `CODEX_MIN_AVAILABLE_MIB`, R2 access, database access, and Codex login.

### Codex job fails

Use both:

```bash
journalctl -u product-hunt-codex.service -n 100 --no-pager
cat /var/lib/product-hunt/logs/RUN_ID__codex.log
```

The Supabase `error` column contains the job-level failure reason.

### Discord fails

Do not rerun Codex. The report remains in R2 and notification delivery retries independently.

## 12. Rollback

Stop Codex processing:

```bash
systemctl disable --now product-hunt-codex.timer
```

Stop creating new Codex jobs by setting this in the collector environment:

```env
ENABLE_CODEX=false
```

Then recreate the collector:

```bash
cd /root/product-hunt-collector
docker compose -f docker-compose.deploy.yml -f dual.compose.yml up -d --force-recreate collectors
```

Keep the upgraded database schema and Windows worker. Do not run an old worker that claims every engine.

