# Cloud collector and storage guide

The cloud side is deliberately separate from LangGraph. It runs deterministic Python collectors, stores `SourceDocument` records, and queues a batch for the Windows worker.

## Minimal production layout

```text
Cloud Scheduler / GitHub Actions
        ↓
Collector container or scheduled Python job
        ↓
PostgreSQL: job status, metadata, dedupe, feedback
Object storage: raw JSONL, HTML/Markdown captures, reports
        ↓
Windows worker: claims pending batch and runs LangGraph locally
```

## PostgreSQL

Use any managed PostgreSQL provider. Create the tables in `cloud/schema.sql`. Keep credentials in the cloud secret manager. Do not commit them to this repository.

### Supabase setup

For this Python backend, open **Connect → Direct connection string** in the
Supabase dashboard. For a DigitalOcean Droplet without guaranteed IPv6, copy
the **Session pooler** connection string (port `5432`) and put it in the VPS
`.env` as `CLOUD_DATABASE_URL`. A direct connection is appropriate when the
Droplet has working IPv6 or the Supabase IPv4 add-on. Do not use the Next.js
framework snippet, `NEXT_PUBLIC_*` variables, or the anonymous browser key for
the collector backend.

If the Droplet is IPv4-only, select the **Session pooler** radio option in
Supabase and use its port `5432` URI. This avoids the paid IPv4 add-on. Use the
Direct connection radio option only when the Droplet has working IPv6 or when
you intentionally enable Supabase's IPv4 add-on.

Example shape:

```dotenv
CLOUD_DATABASE_URL=postgresql://postgres.PROJECT_REF:PASSWORD@POOLER_HOST:5432/postgres?sslmode=require
```

Replace the password with the database password from Supabase. Percent-encode
reserved password characters such as `&`, `#`, `?`, or spaces. Run
`cloud/schema.sql` once in the Supabase SQL Editor before starting the workers.
The current repository defaults to local SQLite until the PostgreSQL storage
adapter is enabled; setting this variable alone must not silently change local
development behavior.

Suggested tables:

- `research_runs`: one row per scheduled run;
- `jobs`: claimable collector and local-processing jobs;
- `source_documents`: canonical URL, source, date, content hash, and object key;
- `observations`: validated evidence records;
- `feedback`: your opportunity decisions.

## Object storage

Use S3, Azure Blob Storage, Google Cloud Storage, or compatible storage. Use this key layout:

```text
runs/<run_id>/raw/<source>.jsonl
runs/<run_id>/extracted/observations.jsonl
runs/<run_id>/reports/<date>.md
```

Store canonical URLs, short permitted quotes, metadata, and a content hash. Apply a retention policy to raw page captures and follow each source's terms.

The deployed collector uses Supabase PostgreSQL for the job queue and
Cloudflare R2 for batch artifacts. Configure `DB_CONNECTION_STRING` and the
R2 S3-compatible variables in both deployment environments. The Windows
worker downloads `input.json` from R2, runs Ollama locally, uploads reports to
R2, and marks the job complete in Supabase.

## Collector contract

Each collector writes one JSON object per line matching `SourceDocument` in `src/product_hunt/schemas.py`. It must preserve `source_url`, `published_at`, retrieval time, and source metadata. It should be idempotent by URL/content hash.

The cloud worker should then create a job payload like:

```json
{
  "job_id": "research-2026-12-19",
  "input_object": "runs/2026-12-19/raw/all.jsonl",
  "status": "pending"
}
```

## Windows worker API contract

If `CLOUD_API_BASE_URL` is configured, expose these authenticated endpoints:

- `POST /v1/workers/heartbeat`
- `POST /v1/jobs/claim`
- `POST /v1/jobs/{job_id}/complete`
- `POST /v1/jobs/{job_id}/fail`

The worker should use a short-lived token and never expose an inbound port from the PC.
## DigitalOcean collector deployment

The collector container is intentionally separate from the local Ollama worker.
It runs API and feed collection on the VPS and creates a job for the Windows
worker. It never requires a GPU or an LLM.

Build the small collector image from this repository. The Dockerfile copies
only `src`, `collectors`, and the cloud loop into the image; the full
repository does not need to be copied to the Droplet.

The repository includes `.github/workflows/build-collector-image.yml`. Push to
the `main` branch or run that workflow manually. It publishes
`ghcr.io/<owner>/product-hunt-collector:latest` using the built-in
`GITHUB_TOKEN`; no application credentials are included in the image.

```bash
# Optional local equivalent when Docker is installed:
docker build -f cloud/Dockerfile -t ghcr.io/YOUR_GITHUB_USER/product-hunt-collector:latest .
docker push ghcr.io/YOUR_GITHUB_USER/product-hunt-collector:latest
```

On the Droplet, copy only `cloud/docker-compose.deploy.yml` and a `.env` file:

```bash
mkdir -p product-hunt-collector
cd product-hunt-collector
# copy docker-compose.deploy.yml here
nano .env
export COLLECTOR_IMAGE=ghcr.io/YOUR_GITHUB_USER/product-hunt-collector:latest
docker compose -f docker-compose.deploy.yml pull
docker compose -f docker-compose.deploy.yml up -d
docker compose -f docker-compose.deploy.yml logs -f collectors
```

Set `COLLECTOR_SOURCES` to the sources for which you have approved credentials.
The default process runs once per hour; set `COLLECTOR_INTERVAL_SECONDS` to a
larger value while testing. Use a managed PostgreSQL/object store adapter for
shared cloud state; the local SQLite artifact store is only a development
fallback.

The Docker service is a long-running wrapper around `collectors.run_all`. A
failed source is recorded in the run manifest and does not prevent other
configured sources from running. Source adapters enforce bounded requests,
authentication requirements, direct provenance, and their terms URL before
the LLM workflow receives any document.
