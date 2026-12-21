from __future__ import annotations

import json
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import psutil


class WorkerProgress:
    """Writes an atomic status snapshot for the tray application."""

    weights = {"extract": 0.70, "cluster": 0.10, "score": 0.10, "review": 0.10}

    def __init__(self, run_id: str, root: str | Path):
        self.run_id = run_id
        self.path = Path(root) / "worker_status.json"
        self.started = time.monotonic()
        self._lock = threading.Lock()
        self._state = {"stage": "waiting", "completed": 0, "total": 0, "message": "Starting"}
        self._stop = threading.Event()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        threading.Thread(target=self._telemetry_loop, daemon=True).start()

    def update(self, stage: str, completed: int, total: int, message: str) -> None:
        with self._lock:
            self._state = {"stage": stage, "completed": completed, "total": total, "message": message}
        self._write_snapshot()

    def close(self) -> None:
        self._stop.set()

    def _telemetry_loop(self) -> None:
        while not self._stop.wait(2):
            self._write_snapshot()

    def _write_snapshot(self) -> None:
        with self._lock:
            stage = self._state["stage"]
            completed = self._state["completed"]
            total = self._state["total"]
            message = self._state["message"]
        if stage in {"load", "failed"}:
            percent = 0.0
        elif stage == "complete":
            percent = 100.0
        else:
            stages = list(self.weights)
            percent = sum(self.weights[name] for name in stages[: stages.index(stage)]) * 100
            if total:
                percent += self.weights[stage] * (completed / total) * 100
        elapsed = time.monotonic() - self.started
        eta = None
        if 0 < percent < 100 and elapsed > 2:
            eta = int(elapsed * (100 - percent) / percent)
        metrics = _system_metrics()
        payload = {
            "run_id": self.run_id,
            "status": "completed" if stage == "complete" else "failed" if stage == "failed" else "running",
            "stage": stage,
            "completed": completed,
            "total": total,
            "percent": round(min(100.0, percent), 1),
            "eta_seconds": eta,
            "message": message,
            **metrics,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        temporary.replace(self.path)


def _system_metrics() -> dict:
    memory = psutil.virtual_memory()
    metrics = {
        "cpu_percent": round(psutil.cpu_percent(), 1),
        "ram_percent": round(memory.percent, 1),
        "ram_used_gb": round(memory.used / (1024**3), 2),
        "ram_total_gb": round(memory.total / (1024**3), 2),
        "gpu_util_percent": None,
        "vram_used_gb": None,
        "vram_total_gb": None,
    }
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=2,
            check=True,
        )
        values = [part.strip() for part in result.stdout.splitlines()[0].split(",")]
        metrics["gpu_util_percent"] = float(values[0])
        metrics["vram_used_gb"] = round(float(values[1]) / 1024, 2)
        metrics["vram_total_gb"] = round(float(values[2]) / 1024, 2)
    except (FileNotFoundError, IndexError, ValueError, subprocess.SubprocessError):
        pass
    return metrics
