from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pystray
from PIL import Image, ImageDraw, ImageOps


PROJECT_ROOT = Path(__file__).resolve().parents[1]
STATUS_PATH = PROJECT_ROOT / os.getenv("PRODUCT_HUNT_DATA_DIR", "data") / "worker_status.json"
LOG_PATH = PROJECT_ROOT / "logs" / "tray.log"
STATUS_STALE_AFTER_SECONDS = 15
COMPLETED_DISPLAY_SECONDS = 10


def log(message: str) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as handle:
            handle.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass


def read_status() -> dict:
    try:
        status = json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {"status": "waiting", "message": "No worker status yet", "percent": 0}

    # A stopped worker leaves its last snapshot on disk. Do not display that
    # snapshot as an active job after the heartbeat has gone stale.
    if status.get("status") == "running":
        try:
            updated_at = datetime.fromisoformat(status["updated_at"])
            age = (datetime.now(timezone.utc) - updated_at.astimezone(timezone.utc)).total_seconds()
            if age > STATUS_STALE_AFTER_SECONDS:
                return {
                    **status,
                    "status": "idle",
                    "percent": 0,
                    "eta_seconds": None,
                    "cpu_percent": None,
                    "ram_percent": None,
                    "ram_used_gb": None,
                    "ram_total_gb": None,
                    "gpu_util_percent": None,
                    "vram_used_gb": None,
                    "vram_total_gb": None,
                    "message": "No worker job is currently running",
                }
        except (KeyError, TypeError, ValueError):
            pass
    elif status.get("status") == "completed":
        try:
            updated_at = datetime.fromisoformat(status["updated_at"])
            age = (datetime.now(timezone.utc) - updated_at.astimezone(timezone.utc)).total_seconds()
            if age > COMPLETED_DISPLAY_SECONDS:
                return {
                    **status,
                    "status": "waiting",
                    "percent": 0,
                    "eta_seconds": None,
                    "message": "Waiting for pending jobs",
                }
        except (KeyError, TypeError, ValueError):
            pass
    return status


def status_text(_item=None) -> str:
    status = read_status()
    eta = status.get("eta_seconds")
    eta_text = f" · ETA {eta // 60}m" if isinstance(eta, int) else ""
    return f"{status.get('status', 'waiting').title()} · {status.get('percent', 0)}%{eta_text}"


def metric_text(_item=None) -> str:
    status = read_status()
    if status.get("status") != "running":
        return "No active job"
    cpu = status.get("cpu_percent")
    ram = f"{status.get('ram_used_gb')} GB (job)" if status.get("ram_total_gb") is None and status.get("ram_used_gb") is not None else f"{status.get('ram_used_gb')}/{status.get('ram_total_gb')} GB"
    gpu = status.get("gpu_util_percent")
    vram = f"{status.get('vram_used_gb')}/{status.get('vram_total_gb')} GB (Ollama)" if status.get("vram_used_gb") is not None else "n/a"
    return f"CPU {cpu if cpu is not None else 'n/a'}% (job) · RAM {ram} · CUDA {gpu if gpu is not None else 'n/a'}% · VRAM {vram}"


def show_dashboard(_icon=None, _item=None) -> None:
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("Product Hunt worker")
    root.geometry("430x240")
    root.resizable(False, False)
    ttk.Label(root, text="Product Hunt worker", font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=18, pady=(16, 4))
    status_label = ttk.Label(root, text="Waiting")
    status_label.pack(anchor="w", padx=18)
    progress = ttk.Progressbar(root, maximum=100, length=390)
    progress.pack(padx=18, pady=10)
    metrics = ttk.Label(root, text="")
    metrics.pack(anchor="w", padx=18)
    message = ttk.Label(root, text="", wraplength=390)
    message.pack(anchor="w", padx=18, pady=(8, 0))

    def refresh() -> None:
        if not root.winfo_exists():
            return
        data = read_status()
        percent = data.get("percent", 0)
        eta = data.get("eta_seconds")
        eta_text = f" · ETA {eta // 60}m" if isinstance(eta, int) else ""
        status_label.configure(text=f"{data.get('status', 'waiting').title()} · {percent}%{eta_text}")
        progress["value"] = percent
        metrics.configure(text=metric_text())
        message.configure(text=data.get("message", ""))
        root.after(1000, refresh)

    root.protocol("WM_DELETE_WINDOW", root.destroy)
    refresh()
    root.mainloop()


def launch_dashboard(_icon=None, _item=None) -> None:
    try:
        pythonw = Path(sys.executable)
        if pythonw.name.lower() == "python.exe":
            candidate = pythonw.with_name("pythonw.exe")
            if candidate.exists():
                pythonw = candidate
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        subprocess.Popen([str(pythonw), "-m", "worker.tray_app", "--dashboard"], cwd=str(PROJECT_ROOT), creationflags=flags, close_fds=True)
        log("dashboard launched")
    except Exception as exc:
        log(f"dashboard launch failed: {exc!r}")


def open_status_folder(_icon=None, _item=None) -> None:
    try:
        os.startfile(str(STATUS_PATH.parent))
    except Exception as exc:
        log(f"status folder launch failed: {exc!r}")


def stop_icon(icon, _item=None) -> None:
    icon.stop()


def create_icon() -> Image.Image:
    asset = Path(__file__).resolve().parent / "assets" / "batman-tray.jpg"
    try:
        # A square center crop keeps Batman visible in the small notification area.
        return ImageOps.fit(Image.open(asset).convert("RGB"), (64, 64), method=Image.Resampling.LANCZOS)
    except (FileNotFoundError, OSError):
        image = Image.new("RGB", (64, 64), (35, 104, 178))
        draw = ImageDraw.Draw(image)
        draw.ellipse((8, 8, 56, 56), fill=(35, 104, 178), outline="white", width=3)
        draw.text((17, 22), "PH", fill="white")
        return image


def main() -> None:
    if "--dashboard" in sys.argv:
        show_dashboard()
        return

    menu = pystray.Menu(
        pystray.MenuItem("Open status dashboard", launch_dashboard, default=True),
        pystray.MenuItem(status_text, None, enabled=False),
        pystray.MenuItem(metric_text, None, enabled=False),
        pystray.MenuItem("Open status folder", open_status_folder),
        pystray.MenuItem("Exit", stop_icon),
    )
    icon = pystray.Icon("product-hunt", create_icon(), "Product Hunt worker", menu=menu)

    def setup(ready_icon) -> None:
        ready_icon.visible = True

        def refresh() -> None:
            while ready_icon.visible:
                try:
                    ready_icon.update_menu()
                except Exception as exc:
                    log(f"menu refresh failed: {exc!r}")
                time.sleep(2)

        threading.Thread(target=refresh, name="tray-menu-refresh", daemon=True).start()

    log("tray starting")
    icon.run(setup=setup)
    log("tray stopped")


if __name__ == "__main__":
    main()
