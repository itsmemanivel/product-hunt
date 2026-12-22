from __future__ import annotations

import json
import os
import subprocess
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import psutil


def _write_status(path: Path, payload: dict) -> None:
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        for attempt in range(3):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(0.05)
    finally:
        temporary.unlink(missing_ok=True)


def write_waiting(root: str | Path) -> None:
    """An idle worker has no active run, ETA or resource consumption to report."""
    _write_status(Path(root) / "worker_status.json", {
        "run_id": None,
        "status": "waiting",
        "stage": "waiting",
        "completed": 0,
        "total": 0,
        "percent": 0,
        "eta_seconds": None,
        "message": "Waiting for pending jobs",
    })


class WorkerProgress:
    """Writes an atomic status snapshot for the tray application."""

    weights = {"extract": 0.70, "cluster": 0.10, "score": 0.10, "review": 0.10}

    def __init__(self, run_id: str, root: str | Path):
        self.run_id = run_id
        self.path = Path(root) / "worker_status.json"
        self.started = time.monotonic()
        self._lock = threading.Lock()
        self._state = {"stage": "load", "completed": 0, "total": 0, "message": "Starting"}
        self._stop = threading.Event()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._telemetry_thread = threading.Thread(target=self._telemetry_loop, daemon=True)
        self._telemetry_thread.start()

    def update(self, stage: str, completed: int, total: int, message: str) -> None:
        with self._lock:
            self._state = {"stage": stage, "completed": completed, "total": total, "message": message}
        self._write_snapshot()

    def close(self) -> None:
        self._stop.set()
        self._telemetry_thread.join(timeout=1)
        with self._lock:
            write_waiting(self.path.parent)

    def _telemetry_loop(self) -> None:
        while not self._stop.wait(2):
            try:
                self._write_snapshot()
            except Exception:
                traceback.print_exc()

    def _write_snapshot(self) -> None:
        with self._lock:
            state = self._state
        stage = state["stage"]
        completed = state["completed"]
        total = state["total"]
        percent = 100.0 if stage == "complete" else 0.0
        if stage in self.weights:
            stages = list(self.weights)
            percent = sum(self.weights[name] for name in stages[: stages.index(stage)]) * 100
            if total:
                percent += self.weights[stage] * (completed / total) * 100
        elif stage not in {"load", "complete", "failed", "waiting"}:
            # Unknown progress stages must never crash the worker loop.
            percent = 0.0
        elapsed = time.monotonic() - self.started
        eta = None
        if 0 < percent < 100 and elapsed > 2:
            eta = int(elapsed * (100 - percent) / percent)
        metrics = _system_metrics() if stage != "waiting" else {}
        payload = {
            "run_id": self.run_id,
            "status": (
                "completed" if stage == "complete"
                else "failed" if stage == "failed"
                else "waiting" if stage == "waiting"
                else "running"
            ),
            "stage": stage,
            "completed": completed,
            "total": total,
            "percent": round(min(100.0, percent), 1),
            "eta_seconds": eta,
            "message": state["message"],
            **metrics,
        }
        with self._lock:
            # A slow GPU sample must not overwrite a newer update or the idle reset.
            if not self._stop.is_set() and state is self._state:
                _write_status(self.path, payload)


def _system_metrics() -> dict:
    worker_process = psutil.Process()
    tracked = {worker_process.pid: worker_process}
    try:
        tracked.update({child.pid: child for child in worker_process.children(recursive=True)})
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        pass
    ollama_processes = {}
    for process in psutil.process_iter(["pid", "name"]):
        try:
            name = (process.info.get("name") or "").lower()
            if "llama-server" in name or name == "ollama.exe":
                ollama_processes[process.pid] = process
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    tracked.update(ollama_processes)

    job_cpu = 0.0
    job_ram = 0
    for process in tracked.values():
        try:
            job_cpu += process.cpu_percent(interval=None)
            job_ram += process.memory_info().rss
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    logical_cpu_count = psutil.cpu_count(logical=True) or 1
    # psutil reports each process relative to one logical core. Normalize the
    # sum to the same whole-machine percentage shown by Task Manager.
    job_cpu_percent = min(100.0, (job_cpu / logical_cpu_count) * 100)
    metrics = {
        "cpu_percent": round(job_cpu_percent, 1),
        "ram_percent": None,
        "ram_used_gb": round(job_ram / (1024**3), 2),
        "ram_total_gb": None,
        "ram_scope": "worker + Ollama processes",
        "gpu_util_percent": None,
        "vram_used_gb": None,
        "vram_total_gb": None,
        "vram_scope": "Ollama compute processes",
    }
    try:
        gpu_result = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        gpu_values = [part.strip() for part in gpu_result.stdout.splitlines()[0].split(",")]
        metrics["gpu_util_percent"] = float(gpu_values[0])
        metrics["vram_total_gb"] = round(float(gpu_values[1]) / 1024, 2)

        compute_result = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        ollama_pids = set(ollama_processes)
        vram_mib = 0.0
        for line in compute_result.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) == 2 and int(parts[0]) in ollama_pids:
                vram_mib += float(parts[1])
        metrics["vram_used_gb"] = round(vram_mib / 1024, 2)
    except (FileNotFoundError, IndexError, ValueError, subprocess.SubprocessError):
        pass
    return metrics
