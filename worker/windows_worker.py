from __future__ import annotations

import os
import socket
import sys
import time
from pathlib import Path

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from product_hunt.storage import ArtifactStore, CloudJobStore, ObjectStorage
from product_hunt.cli import run_batch
from product_hunt.ollama_runtime import ensure_ollama
from worker.progress import WorkerProgress


def notify_discord(object_store: ObjectStorage, run_id: str, report_key: str, markdown_key: str) -> None:
    webhook_url = os.getenv("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        return
    expires_in = int(os.getenv("DISCORD_REPORT_URL_TTL_SECONDS", "604800"))
    report_url = object_store.presigned_url(report_key, expires_in)
    markdown_url = object_store.presigned_url(markdown_key, expires_in)
    if not report_url or not markdown_url:
        raise RuntimeError("R2 presigned report URLs are unavailable")
    content = (
        f"**Product Hunt research completed**\n"
        f"Run: `{run_id}`\n"
        f"[Download JSON report]({report_url}) · [Read Markdown report]({markdown_url})\n"
        f"Links expire in {expires_in // 86400} days."
    )
    response = httpx.post(webhook_url, json={"content": content}, timeout=15.0)
    response.raise_for_status()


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
            progress = WorkerProgress(payload.get("run_id", job_id), os.getenv("PRODUCT_HUNT_DATA_DIR", "data"))
            try:
                input_path = payload["input_path"]
                if cloud_job and payload.get("input_object"):
                    input_path = str(Path(os.getenv("PRODUCT_HUNT_DATA_DIR", "data")) / "runs" / payload["run_id"] / "input.json")
                    object_store.download_file(payload["input_object"], input_path)
                progress.update("load", 0, 0, "Downloading research input")
                output = run_batch(input_path, payload.get("output_path"), progress.update)
                if cloud_job:
                    report_key = f"runs/{payload['run_id']}/reports/{payload['run_id']}.json"
                    markdown_path = Path(output).parent / f"{payload['run_id']}.md"
                    markdown_key = f"runs/{payload['run_id']}/reports/{payload['run_id']}.md"
                    object_store.upload_file(output, report_key)
                    object_store.upload_file(markdown_path, markdown_key)
                    cloud_store.complete(job_id)
                    try:
                        notify_discord(object_store, payload["run_id"], report_key, markdown_key)
                    except Exception as notify_error:
                        print(f"Discord notification failed: {notify_error}")
                else:
                    local_store.complete(job_id)
                progress.update("complete", 1, 1, "Report completed")
                progress.close()
                print(f"completed {job_id}: {output}")
            except Exception as exc:
                if cloud_job:
                    cloud_store.complete(job_id, "failed", type(exc).__name__)
                else:
                    local_store.complete(job_id, "failed")
                progress.update("failed", 0, 0, f"Failed: {type(exc).__name__}")
                progress.close()
                print(f"failed {job_id}: {exc}")
        if poll_once:
            break
        time.sleep(interval)


if __name__ == "__main__":
    main()
