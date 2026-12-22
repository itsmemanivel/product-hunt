"""Shared publication boundary for both research engines and the Windows comparison."""
from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx

from .comparison import render_comparison
from .report import render_markdown
from .schemas import ResearchState
from .storage import Claim, CloudJobStore, ObjectStorage

LABELS = {"ollama": "Ollama", "codex": "ChatGPT / Codex", "comparison": "Consolidated"}
DISCORD_TITLES = {
    "ollama": "Product Hunt research completed · Ollama",
    "codex": "Product Hunt research completed · ChatGPT / Codex",
    "comparison": "Product Hunt consolidated research completed",
}


class QuotaExceeded(Exception):
    """Pause rather than switching providers or charging a fallback key."""


@dataclass
class Result:
    data: dict
    model: str
    tokens: int | None = None


def check_run(run_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,100}", run_id):
        raise ValueError("Invalid run ID")
    return run_id


def notify_discord(objects: ObjectStorage, run_id: str, engine: str, report: str, markdown: str) -> None:
    ttl = min(604800, max(60, int(os.getenv("DISCORD_REPORT_URL_TTL_SECONDS", "604800"))))
    links = [objects.presigned_url(key, ttl) for key in (report, markdown)]
    if not all(links):
        raise RuntimeError("Cannot sign both reports")
    message = (
        f"**{DISCORD_TITLES[engine]}**\nRun: `{run_id}`\n"
        f"[Markdown report]({links[1]}) · [JSON report]({links[0]})\n"
        f"Links valid for {ttl // 60} minutes."
    )
    httpx.post(os.environ["DISCORD_WEBHOOK_URL"], params={"wait": "true"},
               json={"content": message, "allowed_mentions": {"parse": []}}, timeout=15).raise_for_status()


def deliver(store: CloudJobStore, objects: ObjectStorage, job_id: str | None = None) -> None:
    """Retry an outstanding delivery without running research or changing its status."""
    if not os.getenv("DISCORD_WEBHOOK_URL"):
        return
    try:
        row = store.claim_notification(job_id)
        if not row:
            return
        key, run_id, engine, report, markdown, attempt = row
        try:
            notify_discord(objects, run_id, engine, report, markdown)
        except Exception as exc:
            # HTTP exception messages may contain webhook URLs.
            print(f"Discord delivery deferred for {key}: {type(exc).__name__}", flush=True)
            store.notification_result(key, attempt, False)
        else:
            store.notification_result(key, attempt, True)
    except Exception as exc:
        print(f"Notification queue unavailable: {type(exc).__name__}", flush=True)


@contextlib.contextmanager
def keep_lease(store: CloudJobStore, job: Claim):
    stop = threading.Event()

    def refresh():
        while not stop.wait(60):
            try:
                if not store.renew(job):
                    break
            except Exception as exc:
                print(f"Lease renewal unavailable: {type(exc).__name__}", flush=True)

    thread = threading.Thread(target=refresh, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)


def _validate(job: Claim, data: dict) -> None:
    if data.get("run_id") != job.run_id or data.get("engine") != job.engine:
        raise ValueError("Report identity mismatch")
    if job.engine != "comparison":
        if not isinstance(data.get("opportunities"), list):
            raise ValueError("Missing opportunities")
        ResearchState.model_validate(data)


def execute(job: Claim, store: CloudJobStore, objects: ObjectStorage, root: Path,
            compute: Callable[[Path], Result]) -> bool:
    """Cache validated output before any uploads; retry publishing without inference."""
    publishing = False
    with keep_lease(store, job):
        try:
            directory = root / "runs" / check_run(job.run_id) / job.engine
            directory.mkdir(parents=True, exist_ok=True)
            report, markdown = directory / "report.json", directory / "report.md"
            if report.exists():
                data = json.loads(report.read_text(encoding="utf-8"))
                _validate(job, data)
            else:
                result = compute(directory)
                data = {**result.data, "engine": job.engine, "model": result.model, "tokens_used": result.tokens}
                _validate(job, data)
                temp = report.with_suffix(f".{job.attempt}.tmp")
                temp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
                temp.replace(report)
            publishing = True
            body = render_comparison(data) if job.engine == "comparison" else render_markdown(data)
            markdown.write_text(body, encoding="utf-8")
            # Each claim publishes to a distinct prefix, so an expired writer cannot corrupt a winner.
            prefix = f"runs/{job.run_id}/{job.engine}/attempt-{job.attempt}"
            if not store.renew(job):
                print("Lost lease before publication", flush=True)
                return False
            for path in (report, markdown):
                if not objects.upload_file(path, f"{prefix}/{path.name}"):
                    raise RuntimeError("R2 upload unavailable")
        except Exception as exc:
            # Keep the exception location but do not print payloads, URLs or connection strings.
            traceback.print_tb(exc.__traceback__)
            reason = type(exc).__name__
            retry = 3600 if isinstance(exc, QuotaExceeded) else 300 if publishing and job.attempt < 3 else 0
            print(f"{job.job_id}: {reason}; retry_seconds={retry}", flush=True)
            store.finish(job, error=reason, retry_seconds=retry)
            return False
        # A lost DB acknowledgement must not turn an already committed success into failure.
        if not store.finish(job, report=f"{prefix}/report.json", markdown=f"{prefix}/report.md",
                            model=data["model"], tokens=data["tokens_used"]):
            print("Lost lease; ignoring late result", flush=True)
            return False
    print(f"completed {job.job_id}: {report}", flush=True)
    deliver(store, objects, job.job_id)
    return True
