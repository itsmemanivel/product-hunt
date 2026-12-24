from __future__ import annotations

import json
import os
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()


class ArtifactStore:
    """Local artifact store; replace with S3/Azure Blob/GCS in deployment."""

    def __init__(self, root: str | Path | None = None):
        self.root = Path(root or os.getenv("PRODUCT_HUNT_DATA_DIR", "data"))
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / "workflow.sqlite3"
        with sqlite3.connect(self.db) as con:
            con.execute("CREATE TABLE IF NOT EXISTS jobs (job_id TEXT PRIMARY KEY, status TEXT NOT NULL, payload TEXT NOT NULL, updated_at TEXT DEFAULT CURRENT_TIMESTAMP)")
            con.execute("CREATE TABLE IF NOT EXISTS heartbeats (worker_id TEXT PRIMARY KEY, status TEXT NOT NULL, capabilities TEXT NOT NULL, last_seen TEXT DEFAULT CURRENT_TIMESTAMP)")

    def write_json(self, relative_path: str, value: Any) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return path

    def read_json(self, relative_path: str) -> Any:
        return json.loads((self.root / relative_path).read_text(encoding="utf-8"))

    def enqueue(self, job_id: str, payload: dict[str, Any]) -> None:
        with sqlite3.connect(self.db) as con:
            con.execute("INSERT OR REPLACE INTO jobs(job_id, status, payload) VALUES (?, 'pending', ?)", (job_id, json.dumps(payload)))

    def claim_next(self) -> tuple[str, dict[str, Any]] | None:
        with sqlite3.connect(self.db) as con:
            row = con.execute("SELECT job_id, payload FROM jobs WHERE status='pending' ORDER BY updated_at LIMIT 1").fetchone()
            if not row:
                return None
            con.execute("UPDATE jobs SET status='running', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (row[0],))
            return row[0], json.loads(row[1])

    def complete(self, job_id: str, status: str = "completed") -> None:
        with sqlite3.connect(self.db) as con:
            con.execute("UPDATE jobs SET status=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (status, job_id))


class ObjectStorage:
    """Optional S3-compatible object storage adapter (Cloudflare R2 works here).

    Local development remains fully functional when the object-storage variables
    are absent. The boto3 import is lazy so local runs do not require cloud
    credentials or a cloud SDK.
    """

    def __init__(self) -> None:
        self.endpoint = os.getenv("OBJECT_STORAGE_ENDPOINT") or os.getenv("CLOUDFLARE_OBJECT_STORAGE_ENDPOINT")
        self.bucket = os.getenv("OBJECT_STORAGE_BUCKET") or os.getenv("CLOUDFLARE_OBJECT_STORAGE_BUCKET")
        self.access_key_id = os.getenv("OBJECT_STORAGE_ACCESS_KEY_ID") or os.getenv("CLOUDFLARE_OBJECT_STORAGE_ACCESS_KEY_ID")
        self.secret_access_key = os.getenv("OBJECT_STORAGE_SECRET_ACCESS_KEY") or os.getenv("CLOUDFLARE_OBJECT_STORAGE_SECRET_ACCESS_KEY")
        self.region = os.getenv("OBJECT_STORAGE_REGION") or os.getenv("CLOUDFLARE_OBJECT_STORAGE_REGION", "auto")

    @property
    def enabled(self) -> bool:
        return all((self.endpoint, self.bucket, self.access_key_id, self.secret_access_key))

    def _client(self):
        if not self.enabled:
            return None
        try:
            import boto3
        except ImportError as exc:
            raise RuntimeError("Install boto3 to use Cloudflare R2 object storage") from exc
        return boto3.client(
            "s3",
            endpoint_url=self.endpoint,
            aws_access_key_id=self.access_key_id,
            aws_secret_access_key=self.secret_access_key,
            region_name=self.region,
        )

    def upload_file(self, path: str | Path, key: str) -> bool:
        client = self._client()
        if client is None:
            return False
        client.upload_file(str(path), self.bucket, key)
        return True

    def download_file(self, key: str, path: str | Path) -> bool:
        client = self._client()
        if client is None:
            return False
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        client.download_file(self.bucket, key, str(target))
        return True

    def presigned_url(self, key: str, expires_in: int = 604800) -> str | None:
        client = self._client()
        if client is None:
            return None
        return client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires_in,
        )


@dataclass(frozen=True)
class Claim:
    job_id: str
    run_id: str
    engine: str
    attempt: int
    payload: dict[str, Any]


class CloudJobStore:
    """Supabase PostgreSQL queue used between the VPS collector and Windows worker."""

    def __init__(self) -> None:
        self.connection_string = os.getenv("DB_CONNECTION_STRING") or os.getenv("CLOUD_DATABASE_URL")
        if not self.connection_string:
            raise RuntimeError("DB_CONNECTION_STRING is required for the cloud job store")

    def _connect(self):
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("Install psycopg[binary] to use the Supabase job store") from exc
        return psycopg.connect(self.connection_string, connect_timeout=10)

    def enqueue(self, job_id: str, run_id: str, payload: dict[str, Any], *, dual: bool = False) -> None:
        """Publish the entire run atomically. A replay must never reset finished jobs."""
        with self._connect() as con:
            row = con.execute(
                "INSERT INTO research_runs (run_id, status) VALUES (%s, 'pending') "
                "ON CONFLICT (run_id) DO UPDATE SET status = "
                "CASE WHEN research_runs.status = 'collecting' THEN 'pending' "
                "ELSE research_runs.status END "
                "RETURNING status", (run_id,),
            ).fetchone()
            if not row or row[0] in {'running', 'completed'}:
                return
            for engine in (("ollama", "codex") if dual else ("ollama",)):
                con.execute(
                    "INSERT INTO jobs (job_id, run_id, kind, engine, payload) "
                    "VALUES (%s, %s, 'research', %s, %s) "
                    "ON CONFLICT (job_id) DO NOTHING",
                    (f"{job_id}:{engine}" if dual else job_id, run_id, engine, json.dumps(payload)),
                )

    def ensure_research_run(self, run_id: str) -> None:
        """Create the parent run before source telemetry references it."""
        with self._connect() as con:
            con.execute(
                "INSERT INTO research_runs (run_id, status) VALUES (%s, 'collecting') "
                "ON CONFLICT (run_id) DO NOTHING",
                (run_id,),
            )

    def record_collector_source(
        self,
        *,
        run_id: str,
        source: str,
        status: str,
        started_at: str,
        returned_items: int = 0,
        accepted_documents: int = 0,
        skipped_items: int = 0,
        actor_id: str | None = None,
        notes: list[str] | None = None,
        error: str | None = None,
    ) -> None:
        """Upsert source-level collector telemetry without affecting collection."""
        with self._connect() as con:
            con.execute(
                """INSERT INTO collector_source_runs
                   (source_run_id, run_id, source, status, started_at, completed_at,
                    duration_seconds, returned_items, accepted_documents, skipped_items,
                    actor_id, notes, error)
                   VALUES (%s, %s, %s, %s, %s::timestamptz,
                           CASE WHEN %s IN ('completed','skipped','failed') THEN now() END,
                           CASE WHEN %s IN ('completed','skipped','failed')
                                THEN extract(epoch FROM now() - %s::timestamptz) END,
                           %s, %s, %s, %s, %s, %s)
                   ON CONFLICT (run_id, source) DO UPDATE SET
                     status=EXCLUDED.status, completed_at=EXCLUDED.completed_at,
                     duration_seconds=EXCLUDED.duration_seconds,
                     returned_items=EXCLUDED.returned_items,
                     accepted_documents=EXCLUDED.accepted_documents,
                     skipped_items=EXCLUDED.skipped_items,
                     actor_id=EXCLUDED.actor_id, notes=EXCLUDED.notes, error=EXCLUDED.error""",
                (str(uuid.uuid4()), run_id, source, status, started_at, status, status,
                 started_at, returned_items, accepted_documents, skipped_items, actor_id,
                 json.dumps(notes or []), error),
            )

    def record_event(self, *, service: str, event_type: str, run_id: str | None = None,
                     job_id: str | None = None, source: str | None = None,
                     severity: str = "info", payload: dict[str, Any] | None = None) -> None:
        with self._connect() as con:
            con.execute(
                """INSERT INTO telemetry_events
                   (service, event_type, run_id, job_id, source, severity, payload)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (service, event_type, run_id, job_id, source, severity,
                 json.dumps(payload or {})),
            )

    def unsent_events(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as con:
            rows = con.execute(
                """SELECT event_id, occurred_at, service, event_type, run_id, job_id,
                          source, severity, payload
                   FROM telemetry_events WHERE loki_sent_at IS NULL
                   ORDER BY event_id LIMIT %s""", (limit,)
            ).fetchall()
        return [dict(zip(("event_id", "occurred_at", "service", "event_type", "run_id",
                          "job_id", "source", "severity", "payload"), row)) for row in rows]

    def mark_events_sent(self, event_ids: list[int]) -> None:
        if not event_ids:
            return
        with self._connect() as con:
            con.execute("UPDATE telemetry_events SET loki_sent_at=now() WHERE event_id = ANY(%s)", (event_ids,))

    def claim_next(self, worker_id: str, engines: tuple[str, ...] = ("ollama",)) -> Claim | None:
        with self._connect() as con:
            row = con.execute(
                """WITH candidate AS (
                       SELECT job_id FROM jobs
                       WHERE engine = ANY(%s) AND kind IN ('research', 'comparison')
                         AND ((status = 'pending' AND available_at <= now())
                              OR (status = 'running' AND lease_expires_at < now()))
                       ORDER BY (engine = 'comparison') DESC, updated_at, job_id
                       FOR UPDATE SKIP LOCKED LIMIT 1
                   )
                   UPDATE jobs j SET status = 'running', claimed_by = %s, claimed_at = now(),
                       updated_at = now(), attempt_count = attempt_count + 1, error = NULL,
                       lease_expires_at = now() + interval '5 minutes'
                   FROM candidate c WHERE j.job_id = c.job_id
                   RETURNING j.job_id, j.run_id, j.engine, j.attempt_count, j.payload""",
                (list(engines), worker_id),
            ).fetchone()
            if not row:
                return None
            con.execute("UPDATE research_runs SET status='running', completed_at=NULL WHERE run_id=%s", (row[1],))
            return Claim(*row)

    def renew(self, job: Claim) -> bool:
        with self._connect() as con:
            return con.execute(
                """UPDATE jobs SET lease_expires_at=now()+interval '5 minutes', updated_at=now()
                   WHERE job_id=%s AND attempt_count=%s AND status='running' AND lease_expires_at > now()""",
                (job.job_id, job.attempt),
            ).rowcount == 1

    def finish(self, job: Claim, *, report: str | None = None, markdown: str | None = None,
               model: str | None = None, tokens: int | None = None, error: str | None = None,
               retry_seconds: int = 0) -> bool:
        """Fence late attempts. Only the second successful engine queues a comparison."""
        status = "pending" if retry_seconds else "failed" if error else "completed"
        if status == "completed" and not (report and markdown):
            raise ValueError("Both report objects are required")
        with self._connect() as con:
            changed = con.execute(
                """UPDATE jobs SET status=%s, error=%s, updated_at=now(), lease_expires_at=NULL,
                       model=%s, tokens_used=%s, duration_seconds=extract(epoch FROM now()-claimed_at),
                       report_object_key=%s, markdown_object_key=%s,
                       available_at=now()+%s * interval '1 second',
                       notification_status=%s, notify_after=now()
                   WHERE job_id=%s AND attempt_count=%s AND status='running' AND lease_expires_at > now()""",
                (status, error, model, tokens, report, markdown, retry_seconds,
                 "pending" if status == "completed" else None, job.job_id, job.attempt),
            ).rowcount
            if not changed:
                return False
            # Serialize sibling completions before reading the other engine's committed result.
            con.execute("SELECT run_id FROM research_runs WHERE run_id=%s FOR UPDATE", (job.run_id,))
            rows = con.execute(
                "SELECT engine,status,report_object_key FROM jobs WHERE run_id=%s "
                "AND kind IN ('research','comparison')", (job.run_id,),
            ).fetchall()
            states = {engine: state for engine, state, key in rows}
            if ("comparison" not in states and states.get("ollama") == states.get("codex") == "completed"):
                inputs = {engine: key for engine, _, key in rows}
                con.execute(
                    "INSERT INTO jobs(job_id,run_id,kind,engine,payload) "
                    "VALUES (%s,%s,'comparison','comparison',%s) ON CONFLICT DO NOTHING",
                    (f"comparison:{job.run_id}", job.run_id,
                     json.dumps({"run_id": job.run_id, "reports": inputs})),
                )
                states["comparison"] = "pending"
            terminal = all(s in {"completed", "failed"} for s in states.values())
            parent = ("failed" if "failed" in states.values() else "completed") if terminal else "running"
            con.execute(
                "UPDATE research_runs SET status=%s, completed_at=CASE WHEN %s THEN now() END WHERE run_id=%s",
                (parent, terminal, job.run_id),
            )
            return True

    def claim_notification(self, job_id: str | None = None):
        with self._connect() as con:
            return con.execute(
                """WITH candidate AS (
                       SELECT job_id FROM jobs WHERE notification_status='pending' AND status='completed'
                         AND notify_after<=now() AND (%s::text IS NULL OR job_id=%s)
                       ORDER BY notify_after FOR UPDATE SKIP LOCKED LIMIT 1
                   )
                   UPDATE jobs j SET notify_after=now()+interval '2 minutes',
                       notification_attempts=notification_attempts+1
                   FROM candidate c WHERE j.job_id=c.job_id
                   RETURNING j.job_id, j.run_id, j.engine, j.report_object_key,
                             j.markdown_object_key, j.notification_attempts""", (job_id, job_id),
            ).fetchone()

    def notification_result(self, job_id: str, attempt: int, sent: bool) -> None:
        with self._connect() as con:
            con.execute(
                """UPDATE jobs SET notification_status=%s, notify_after=now()+interval '5 minutes'
                   WHERE job_id=%s AND notification_attempts=%s AND notification_status='pending'""",
                ("sent" if sent else "pending", job_id, attempt),
            )

    def heartbeat(self, worker_id: str, capabilities: list[str]) -> None:
        with self._connect() as con:
            with con.cursor() as cur:
                cur.execute(
                    "INSERT INTO worker_heartbeats (worker_id, status, capabilities, last_seen) VALUES (%s, 'online', %s, now()) "
                    "ON CONFLICT (worker_id) DO UPDATE SET status = 'online', capabilities = EXCLUDED.capabilities, last_seen = now()",
                    (worker_id, json.dumps(capabilities)),
                )
