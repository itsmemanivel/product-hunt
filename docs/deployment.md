# Deployment guide

This deploys the dual-engine pipeline:

- DigitalOcean Docker collector -> R2 documents + Supabase jobs
- DigitalOcean Codex worker -> Codex CLI -> R2 Codex report
- Windows worker -> Ollama report + deterministic comparison
- Discord -> separate Ollama, Codex, and consolidated notifications

See [architecture.md](architecture.md) for the flowchart.

## Configuration locations

| Location | Purpose |
|---|---|
| Droplet `/root/product-hunt-collector/.env` | Collector settings |
| Droplet `/etc/product-hunt/broker.env` | Codex worker secrets |
| Windows project `.env` | Ollama worker settings |
| Supabase | Job queue and status |
| R2 | Documents and reports |

Never commit real environment files or secrets.

## 1. Apply the database schema

In Supabase SQL Editor, run the complete [cloud/schema.sql](../cloud/schema.sql).

Verify:

```sql
select job_id, engine, status, attempt_count, updated_at
from jobs order by updated_at desc limit 20;
```

## 2. Build and deploy the collector

From Windows, after reviewing changes:

```powershell
git add .
git commit -m "Add dual engine research pipeline"
git push origin master
```

Wait for GitHub Actions to publish the image. Then on the Droplet:

```bash
cd /root/product-hunt-collector
docker compose -f docker-compose.deploy.yml pull collectors
docker compose -f docker-compose.deploy.yml up -d --force-recreate collectors
docker compose -f docker-compose.deploy.yml ps
docker compose -f docker-compose.deploy.yml logs --tail=50 collectors
```

This deploys only the collector. Keep this setting initially:

```env
ENABLE_CODEX=false
```

## 3. Install the Codex worker

The Codex worker is separate from Docker. It runs as a restricted systemd service using the authenticated `codexworker` Linux account.

### 3.1 Copy the broker bundle

From Windows, replace the address and run:

```powershell
$droplet = 'root@YOUR_DROPLET_ADDRESS'
$bundle = Join-Path $env:TEMP 'product-hunt-broker.tar.gz'
tar.exe -czf $bundle cloud/collector_requirements.txt cloud/codex_runner.py cloud/product-hunt-codex.service cloud/product-hunt-codex.timer cloud/product-hunt-codex.sudoers cloud/dual.compose.yml src/product_hunt/__init__.py src/product_hunt/storage.py src/product_hunt/schemas.py src/product_hunt/report.py src/product_hunt/jobs.py src/product_hunt/comparison.py src/product_hunt/codex_worker.py src/product_hunt/codex_analysis.py
scp.exe $bundle "$($droplet):/root/product-hunt-broker.tar.gz"
```

### 3.2 Install files on the Droplet

Run as root:

```bash
# The upload placed the archive in /root. Move it into the installation area.
mkdir -p /opt/product-hunt
mv product-hunt-broker.tar.gz /opt/product-hunt/product-hunt-broker.tar.gz

# Extract the broker files.
cd /opt/product-hunt
tar --no-same-owner -xzf product-hunt-broker.tar.gz

apt-get update
apt-get install -y python3-venv sudo bubblewrap time
useradd --system --create-home --home-dir /var/lib/product-hunt --shell /usr/sbin/nologin researchbroker 2>/dev/null || true
install -d -o root -g root -m 0755 /opt/product-hunt
install -d -o root -g root -m 0700 /etc/product-hunt
install -d -o researchbroker -g researchbroker -m 0700 /var/lib/product-hunt
chmod -R go-w cloud src
python3 -m venv venv
venv/bin/python -m pip install -r cloud/collector_requirements.txt
```

Confirm that extraction succeeded:

```bash
test -f /opt/product-hunt/cloud/codex_runner.py && echo "broker files extracted"
test -f /opt/product-hunt/cloud/product-hunt-codex.service && echo "systemd files extracted"
```

Confirm Codex login:

```bash
sudo -iu codexworker sh -c 'command -v codex && codex --version && codex login status'
```

### 3.3 Create broker secrets

```bash
touch /etc/product-hunt/broker.env
chmod 600 /etc/product-hunt/broker.env
nano /etc/product-hunt/broker.env
```

Use the real values:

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

Install services:

```bash
visudo -cf /opt/product-hunt/cloud/product-hunt-codex.sudoers
install -o root -g root -m 0440 /opt/product-hunt/cloud/product-hunt-codex.sudoers /etc/sudoers.d/product-hunt-codex
install -m 0644 /opt/product-hunt/cloud/product-hunt-codex.service /opt/product-hunt/cloud/product-hunt-codex.timer /etc/systemd/system/
systemctl daemon-reload
```

## 4. Benchmark before enabling Codex

This does not claim a real job or write an R2 report:

```bash
RUN_ID=YOUR_EXISTING_RUN_ID
systemd-run --wait --pipe --collect --uid=researchbroker \
  --working-directory=/opt/product-hunt \
  --property=EnvironmentFile=/etc/product-hunt/broker.env \
  --property=MemoryHigh=320M --property=MemoryMax=400M \
  --setenv=PYTHONPATH=/opt/product-hunt/src \
  --setenv=PRODUCT_HUNT_DATA_DIR=/var/lib/product-hunt \
  /opt/product-hunt/venv/bin/python -m product_hunt.codex_worker --benchmark "$RUN_ID"
```

Continue only if it prints:

```text
Benchmark: documents=... tokens=... opportunities=...
```

## 5. Enable the dual-engine test

On the Droplet:

```bash
cd /root/product-hunt-collector
nano .env
# Set ENABLE_CODEX=true
docker compose -f docker-compose.deploy.yml pull collectors
docker compose -f docker-compose.deploy.yml up -d --force-recreate collectors
```

Install the overlay and start the Codex timer:

```bash
cp /opt/product-hunt/cloud/dual.compose.yml ./dual.compose.yml
docker compose -f docker-compose.deploy.yml -f dual.compose.yml config --quiet
docker compose -f docker-compose.deploy.yml -f dual.compose.yml up -d --force-recreate collectors
systemctl enable --now product-hunt-codex.timer
systemctl list-timers product-hunt-codex.timer
```

Each new run creates one `ollama` job and one `codex` job. After both reports complete, Windows creates one `comparison` job.

## 6. Verify

Supabase:

```sql
select job_id, engine, status, claimed_by, error, report_object_key, updated_at
from jobs order by updated_at desc limit 20;
```

Expected:

```text
ollama      completed
codex       completed
comparison  completed
```

Droplet:

```sh
# Check Codex timer
systemctl status product-hunt-codex.timer --no-pager

# View Codex logs
journalctl -u product-hunt-codex.service -n 50 --no-pager

# View collector logs
docker compose -f docker-compose.deploy.yml logs --tail=50 collectors

# Check memory
free -h

# Check container usage
docker stats --no-stream

# Check the next scheduled run:
systemctl list-timers product-hunt-codex.timer

# Check the latest executions:
journalctl -u product-hunt-codex.service -n 100 --no-pager

# Follow live execution:
journalctl -u product-hunt-codex.service -f

# Check whether a Codex process is currently running:
systemctl status product-hunt-codex.service --no-pager
pgrep -af codex
```

Windows:

```powershell
Get-ScheduledTask -TaskName ProductHuntResearchWorker,ProductHuntResearchTray
Get-Content .\logs\worker.log -Tail 50
Get-ChildItem .\logs\jobs | Sort-Object LastWriteTime -Descending | Select-Object -First 5
```

## Troubleshooting

- No Codex job: check `ENABLE_CODEX=true`, schema migration, and collector recreation.
- Codex pending: check the systemd timer, Codex login, R2/DB access, and memory threshold.
- Ollama pending: check Ollama and the Windows scheduled task.
- One engine fails: the other can finish; comparison waits for both research jobs.
- Discord fails: reports remain in R2 and notification retries independently.
- Stuck old jobs: inspect [postgres.sql](postgres.sql). Do not run an old worker that claims every engine.

## Rollback

```bash
cd /root/product-hunt-collector
nano .env
# Set ENABLE_CODEX=false
docker compose -f docker-compose.deploy.yml -f dual.compose.yml up -d --force-recreate collectors
systemctl disable --now product-hunt-codex.timer
```

Keep the upgraded schema and Windows worker. Do not reinstall the old unfiltered worker.

