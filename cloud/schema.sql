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
