CREATE TABLE IF NOT EXISTS research_runs (
  run_id TEXT PRIMARY KEY,
  status TEXT NOT NULL DEFAULT 'collecting',
  window_start DATE,
  window_end DATE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY,
  run_id TEXT REFERENCES research_runs(run_id),
  kind TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  payload JSONB NOT NULL,
  claimed_by TEXT,
  claimed_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  error TEXT
);

CREATE INDEX IF NOT EXISTS jobs_pending_idx ON jobs(status, updated_at);

-- Additive migration: pre-existing research jobs belong to the Windows worker.
ALTER TABLE jobs
  ADD COLUMN IF NOT EXISTS engine TEXT NOT NULL DEFAULT 'ollama'
    CHECK (engine IN ('ollama', 'codex', 'comparison')),
  ADD COLUMN IF NOT EXISTS attempt_count INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  ADD COLUMN IF NOT EXISTS model TEXT,
  ADD COLUMN IF NOT EXISTS duration_seconds DOUBLE PRECISION,
  ADD COLUMN IF NOT EXISTS tokens_used BIGINT,
  ADD COLUMN IF NOT EXISTS report_object_key TEXT,
  ADD COLUMN IF NOT EXISTS markdown_object_key TEXT,
  ADD COLUMN IF NOT EXISTS notification_status TEXT,
  ADD COLUMN IF NOT EXISTS notification_attempts INTEGER NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS notify_after TIMESTAMPTZ;

CREATE UNIQUE INDEX IF NOT EXISTS jobs_run_engine_idx ON jobs(run_id, engine)
  WHERE kind IN ('research', 'comparison');
CREATE INDEX IF NOT EXISTS jobs_engine_queue_idx ON jobs(engine, status, available_at);
CREATE INDEX IF NOT EXISTS jobs_notifications_idx ON jobs(notify_after)
  WHERE notification_status = 'pending';

CREATE TABLE IF NOT EXISTS worker_heartbeats (
  worker_id TEXT PRIMARY KEY,
  status TEXT NOT NULL,
  capabilities JSONB NOT NULL DEFAULT '[]'::jsonb,
  last_seen TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS source_documents (
  document_id UUID PRIMARY KEY,
  run_id TEXT REFERENCES research_runs(run_id),
  source TEXT NOT NULL,
  source_url TEXT NOT NULL,
  published_at DATE,
  title TEXT,
  author TEXT,
  content_hash TEXT NOT NULL,
  object_key TEXT,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  retrieved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE(source, source_url, content_hash)
);

CREATE TABLE IF NOT EXISTS observations (
  observation_id UUID PRIMARY KEY,
  run_id TEXT REFERENCES research_runs(run_id),
  cluster TEXT,
  source TEXT NOT NULL,
  source_url TEXT NOT NULL,
  published_at DATE,
  payload JSONB NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS feedback (
  feedback_id UUID PRIMARY KEY,
  cluster TEXT NOT NULL,
  label TEXT NOT NULL,
  note TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);


######################################################
###############  TELEMETRY TABLES  ###################
######################################################

-- One row per source execution. This makes empty, misconfigured, or degraded
-- collectors visible without inspecting R2 objects manually.
CREATE TABLE IF NOT EXISTS collector_source_runs (
  source_run_id UUID PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES research_runs(run_id),
  source TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'skipped', 'failed')),
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at TIMESTAMPTZ,
  duration_seconds DOUBLE PRECISION,
  returned_items INTEGER NOT NULL DEFAULT 0,
  accepted_documents INTEGER NOT NULL DEFAULT 0,
  skipped_items INTEGER NOT NULL DEFAULT 0,
  actor_id TEXT,
  notes JSONB NOT NULL DEFAULT '[]'::jsonb,
  error TEXT,
  UNIQUE(run_id, source)
);

CREATE INDEX IF NOT EXISTS collector_source_runs_status_idx
  ON collector_source_runs(status, started_at DESC);

CREATE TABLE IF NOT EXISTS telemetry_events (
  event_id BIGSERIAL PRIMARY KEY,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  service TEXT NOT NULL,
  event_type TEXT NOT NULL,
  run_id TEXT REFERENCES research_runs(run_id),
  job_id TEXT REFERENCES jobs(job_id),
  source TEXT,
  severity TEXT NOT NULL DEFAULT 'info' CHECK (severity IN ('debug','info','warning','error')),
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  loki_sent_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS telemetry_events_shipper_idx ON telemetry_events(loki_sent_at, occurred_at);
CREATE INDEX IF NOT EXISTS telemetry_events_lookup_idx ON telemetry_events(run_id, occurred_at DESC);
