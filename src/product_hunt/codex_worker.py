"""One bounded Linux invocation per timer tick; no manual Ollama job access."""
from __future__ import annotations

import argparse
import contextlib
import os
import socket
import sys
import time
from pathlib import Path

from .codex_analysis import analyze
from .jobs import QuotaExceeded, Result, check_run, deliver, execute
from .report import render_markdown
from .schemas import ResearchBatch
from .storage import CloudJobStore, ObjectStorage


def research(objects: ObjectStorage, run_id: str, directory: Path, *, benchmark=False) -> Result:
    target = directory / "input.json"
    if not objects.download_file(f"runs/{check_run(run_id)}/input.json", target):
        raise RuntimeError("R2 unavailable")
    batch = ResearchBatch.model_validate_json(target.read_bytes())
    if batch.run_id != run_id:
        raise ValueError("R2 run mismatch")
    return analyze(batch, directory, benchmark=benchmark)


def run_once(root: Path, benchmark: str | None = None) -> None:
    objects = ObjectStorage()
    if not objects.enabled:
        raise RuntimeError("R2 configuration missing")
    if benchmark:
        directory = root / "benchmark" / check_run(benchmark)
        directory.mkdir(parents=True, exist_ok=True)
        result = research(objects, benchmark, directory, benchmark=True)
        (directory / "preview.md").write_text(render_markdown(result.data), encoding="utf-8")
        print(f"Benchmark: documents={result.data['documents_processed']} tokens={result.tokens} "
              f"opportunities={len(result.data['opportunities'])}")
        return

    store = CloudJobStore()
    worker = os.getenv("WORKER_ID") or f"codex:{socket.gethostname()}"
    store.heartbeat(worker, ["codex", "r2"])
    deliver(store, objects)
    pause = root / "quota.pause"
    if pause.exists() and time.time() - pause.stat().st_mtime < 3600:
        print("Codex quota cooldown", flush=True)
        return
    job = store.claim_next(worker, ("codex",))
    if not job:
        return

    def compute(directory):
        if job.payload.get("input_object") != f"runs/{job.run_id}/input.json":
            raise ValueError("Unexpected input key")
        try:
            return research(objects, job.run_id, directory)
        except QuotaExceeded:
            pause.touch()
            raise

    with (root / "logs" / f"{check_run(job.run_id)}__codex.log").open("a", encoding="utf-8", buffering=1) as log:
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            print(f"Starting {job.job_id} attempt {job.attempt}")
            execute(job, store, objects, root, compute)


def main() -> None:
    import fcntl

    parser = argparse.ArgumentParser()
    parser.add_argument("--benchmark", metavar="RUN_ID", help="read up to 25 documents; no queue or remote writes")
    args = parser.parse_args()
    root = Path(os.getenv("PRODUCT_HUNT_DATA_DIR", "/var/lib/product-hunt"))
    (root / "logs").mkdir(parents=True, exist_ok=True)
    with (root / "collector.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another run is active; defer this tick")
            return
        available = next(int(line.split()[1]) // 1024 for line in Path("/proc/meminfo").read_text().splitlines()
                         if line.startswith("MemAvailable:"))
        if available < int(os.getenv("CODEX_MIN_AVAILABLE_MIB", "350")):
            print(f"Deferring: only {available} MiB available")
            return
        run_once(root, args.benchmark)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Codex worker failed: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)
