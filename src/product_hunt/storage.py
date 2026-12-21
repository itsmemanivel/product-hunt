from __future__ import annotations

import json
import os
import sqlite3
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
        return psycopg.connect(self.connection_string)

    def enqueue(self, job_id: str, run_id: str, payload: dict[str, Any]) -> None:
        with self._connect() as con:
            with con.cursor() as cur:
                cur.execute(
                    "INSERT INTO research_runs (run_id, status) VALUES (%s, 'collecting') "
                    "ON CONFLICT (run_id) DO UPDATE SET status = EXCLUDED.status",
                    (run_id,),
                )
                cur.execute(
                    "INSERT INTO jobs (job_id, run_id, kind, status, payload) VALUES (%s, %s, 'research', 'pending', %s) "
                    "ON CONFLICT (job_id) DO UPDATE SET status = 'pending', payload = EXCLUDED.payload, updated_at = now()",
                    (job_id, run_id, json.dumps(payload)),
                )

    def claim_next(self, worker_id: str) -> tuple[str, dict[str, Any]] | None:
        with self._connect() as con:
            with con.cursor() as cur:
                cur.execute(
                    "SELECT job_id, payload FROM jobs WHERE status = 'pending' "
                    "ORDER BY updated_at FOR UPDATE SKIP LOCKED LIMIT 1"
                )
                row = cur.fetchone()
                if not row:
                    return None
                cur.execute(
                    "UPDATE jobs SET status = 'running', claimed_by = %s, claimed_at = now(), updated_at = now() WHERE job_id = %s",
                    (worker_id, row[0]),
                )
                return row[0], row[1]

    def complete(self, job_id: str, status: str = "completed", error: str | None = None) -> None:
        with self._connect() as con:
            with con.cursor() as cur:
                cur.execute(
                    "UPDATE jobs SET status = %s, error = %s, updated_at = now() WHERE job_id = %s",
                    (status, error, job_id),
                )
                if status in {"completed", "failed"}:
                    cur.execute(
                        "UPDATE research_runs SET status = %s, completed_at = now() "
                        "WHERE run_id = (SELECT run_id FROM jobs WHERE job_id = %s)",
                        (status, job_id),
                    )

    def heartbeat(self, worker_id: str, capabilities: list[str]) -> None:
        with self._connect() as con:
            with con.cursor() as cur:
                cur.execute(
                    "INSERT INTO worker_heartbeats (worker_id, status, capabilities, last_seen) VALUES (%s, 'online', %s, now()) "
                    "ON CONFLICT (worker_id) DO UPDATE SET status = 'online', capabilities = EXCLUDED.capabilities, last_seen = now()",
                    (worker_id, json.dumps(capabilities)),
                )
