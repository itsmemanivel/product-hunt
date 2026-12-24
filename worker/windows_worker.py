from __future__ import annotations

import contextlib
import json
import os
import re
import socket
import sys
import time
import traceback
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from product_hunt.storage import ArtifactStore, Claim, CloudJobStore, ObjectStorage
from product_hunt.jobs import Result, deliver, execute
from product_hunt.comparison import compare
from product_hunt.cli import run_batch
from product_hunt.ollama_runtime import ensure_ollama
from product_hunt.telemetry import ship_events
from worker.progress import WorkerProgress, write_waiting


def _cloud_result(job: Claim, objects: ObjectStorage, directory: Path, update) -> Result:
    if job.engine == "comparison":
        update("load", 0, 0, "Comparing Ollama and ChatGPT reports")
        reports = {}
        for engine in ("ollama", "codex"):
            key = job.payload["reports"][engine]
            if not key.startswith(f"runs/{job.run_id}/{engine}/"):
                raise ValueError("Invalid comparison source")
            path = directory / f"{engine}.json"
            if not objects.download_file(key, path):
                raise RuntimeError("Missing engine report")
            reports[engine] = json.loads(path.read_text(encoding="utf-8"))
        return Result(compare(job.run_id, reports), "deterministic-v1")

    if job.engine != "ollama":
        raise ValueError("Unsupported Windows job")
    path = directory.parent / "input.json"
    if job.payload["input_object"] != f"runs/{job.run_id}/input.json":
        raise ValueError("Invalid research input")
    if not objects.download_file(job.payload["input_object"], path):
        raise RuntimeError("Missing research input")
    if json.loads(path.read_text(encoding="utf-8")).get("run_id") != job.run_id:
        raise ValueError("Mismatched research input")
    output = run_batch(str(path), None, update)
    return Result(json.loads(output.read_text(encoding="utf-8")), os.getenv("OLLAMA_MODEL", "gemma3:12b"))


def heartbeat(store: ArtifactStore, worker_id: str) -> None:
    with __import__("sqlite3").connect(store.db) as con:
        con.execute(
            "INSERT OR REPLACE INTO heartbeats(worker_id, status, capabilities, last_seen) VALUES (?, 'online', ?, CURRENT_TIMESTAMP)",
            (worker_id, '["windows", "local-llm", "gpu"]'),
        )


def _job_log_path(job_id: str, payload: dict) -> Path:
    run_id = str(payload.get("run_id", job_id))
    safe_job = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(job_id))
    safe_run = re.sub(r"[^A-Za-z0-9_.-]+", "_", run_id)
    directory = PROJECT_ROOT / "logs" / "jobs"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{safe_run}__{safe_job}.log"


def _try_progress(action, *args):
    """Tray telemetry is best effort and must never change the queue outcome."""
    try:
        return action(*args)
    except Exception:
        print("Worker progress unavailable:", flush=True)
        traceback.print_exc()
        return None


def process_job(job_id: str, payload: dict, cloud_job: Claim | None, object_store: ObjectStorage, cloud_store, local_store) -> Path:
    """Process one job and write all job-specific output to its own log."""
    log_path = _job_log_path(job_id, payload)
    with log_path.open("a", encoding="utf-8", buffering=1) as job_log:
        with contextlib.redirect_stdout(job_log), contextlib.redirect_stderr(job_log):
            print(f"starting job {job_id}", flush=True)
            progress = _try_progress(WorkerProgress, payload.get("run_id", job_id), os.getenv("PRODUCT_HUNT_DATA_DIR", "data"))

            def update(stage: str, completed: int, total: int, message: str) -> None:
                if progress is not None:
                    _try_progress(progress.update, stage, completed, total, message)

            try:
                update("load", 0, 0, "Loading research input")
                if cloud_job:
                    success = execute(
                        cloud_job, cloud_store, object_store, local_store.root,
                        lambda directory: _cloud_result(cloud_job, object_store, directory, update),
                    )
                    if success:
                        update("complete", 1, 1, "Report completed")
                    else:
                        update("failed", 0, 0, "Report failed or deferred. See job log.")
                    return log_path
                output = run_batch(payload["input_path"], payload.get("output_path"), update)
                local_store.complete(job_id)
            except Exception as exc:
                print(f"failed {job_id}: {type(exc).__name__}", flush=True)
                traceback.print_tb(exc.__traceback__)
                # Cloud transitions are fenced inside execute; uncertain commits expire safely.
                if not cloud_job:
                    local_store.complete(job_id, "failed")
                update("failed", 0, 0, f"Failed: {type(exc).__name__}")
            else:
                print(f"completed {job_id}: {output}", flush=True)
                update("complete", 1, 1, "Report completed")
            finally:
                if progress is not None:
                    _try_progress(progress.close)
    return log_path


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
        heartbeat(local_store, worker_id)
        claim = None
        if cloud_store:
            deliver(cloud_store, object_store)
            try:
                try:
                    shipped = ship_events(cloud_store)
                    if shipped:
                        print(f"Shipped {shipped} telemetry events to Grafana", flush=True)
                except Exception as exc:
                    print(f"Telemetry shipper unavailable: {type(exc).__name__}", flush=True)
                cloud_store.heartbeat(worker_id, ["windows", "ollama", "comparison", "r2"])
                if not ollama_ready:
                    claim = cloud_store.claim_next(worker_id, ("comparison",))
            except Exception as exc:
                print(f"Cloud queue unavailable: {type(exc).__name__}", flush=True)
        if not claim and not ollama_ready:
            try:
                ensure_ollama()
                ollama_ready = True
            except Exception as exc:
                print(f"Ollama not ready: {type(exc).__name__}", flush=True)
        if not claim and cloud_store and ollama_ready:
            try:
                claim = cloud_store.claim_next(worker_id, ("ollama", "comparison"))
            except Exception as exc:
                print(f"Cloud queue unavailable: {type(exc).__name__}", flush=True)
        job = (claim.job_id, claim.payload) if claim else local_store.claim_next() if ollama_ready else None
        if job:
            job_id, payload = job
            log_path = process_job(job_id, payload, claim, object_store, cloud_store, local_store)
            print(f"finished job {job_id}; details: {log_path}", flush=True)
            if not poll_once:
                continue
        else:
            _try_progress(write_waiting, local_store.root)
        if poll_once:
            break
        time.sleep(interval)


if __name__ == "__main__":
    main()
