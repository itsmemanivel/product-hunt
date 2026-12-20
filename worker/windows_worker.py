from __future__ import annotations

import os
import socket
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from product_hunt.storage import ArtifactStore, CloudJobStore, ObjectStorage
from product_hunt.cli import run_batch
from product_hunt.ollama_runtime import ensure_ollama


def heartbeat(store: ArtifactStore, worker_id: str) -> None:
    with __import__("sqlite3").connect(store.db) as con:
        con.execute(
            "INSERT OR REPLACE INTO heartbeats(worker_id, status, capabilities, last_seen) VALUES (?, 'online', ?, CURRENT_TIMESTAMP)",
            (worker_id, '["windows", "local-llm", "gpu"]'),
        )


def main() -> None:
    local_store = ArtifactStore()
    object_store = ObjectStorage()
    cloud_store = None
    if object_store.enabled and (os.getenv("DB_CONNECTION_STRING") or os.getenv("CLOUD_DATABASE_URL")):
        cloud_store = CloudJobStore()
    worker_id = os.getenv("WORKER_ID", socket.gethostname())
    interval = int(os.getenv("HEARTBEAT_INTERVAL_SECONDS", "30"))
    poll_once = os.getenv("WORKER_ONCE", "false").lower() == "true"
    ollama_ready = False
    while True:
        if not ollama_ready:
            try:
                ensure_ollama()
                ollama_ready = True
            except Exception as exc:
                print(f"Ollama not ready: {exc}")
        heartbeat(local_store, worker_id)
        if cloud_store:
            try:
                cloud_store.heartbeat(worker_id, ["windows", "local-llm", "gpu", "r2"])
            except Exception as exc:
                print(f"Cloud heartbeat unavailable: {exc}")
        if not ollama_ready:
            if poll_once:
                break
            time.sleep(interval)
            continue
        job = None
        cloud_job = False
        if cloud_store:
            try:
                job = cloud_store.claim_next(worker_id)
                cloud_job = job is not None
            except Exception as exc:
                print(f"Cloud queue unavailable: {exc}")
        if job is None:
            job = local_store.claim_next()
        if job:
            job_id, payload = job
            try:
                input_path = payload["input_path"]
                if cloud_job and payload.get("input_object"):
                    input_path = str(Path(os.getenv("PRODUCT_HUNT_DATA_DIR", "data")) / "runs" / payload["run_id"] / "input.json")
                    object_store.download_file(payload["input_object"], input_path)
                output = run_batch(input_path, payload.get("output_path"))
                if cloud_job:
                    report_key = f"runs/{payload['run_id']}/reports/{payload['run_id']}.json"
                    markdown_path = Path(output).parent / f"{payload['run_id']}.md"
                    object_store.upload_file(output, report_key)
                    object_store.upload_file(markdown_path, f"runs/{payload['run_id']}/reports/{payload['run_id']}.md")
                    cloud_store.complete(job_id)
                else:
                    local_store.complete(job_id)
                print(f"completed {job_id}: {output}")
            except Exception as exc:
                if cloud_job:
                    cloud_store.complete(job_id, "failed", type(exc).__name__)
                else:
                    local_store.complete(job_id, "failed")
                print(f"failed {job_id}: {exc}")
        if poll_once:
            break
        time.sleep(interval)


if __name__ == "__main__":
    main()
