from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import pystray
from PIL import Image, ImageDraw


STATUS_PATH = Path(os.getenv("PRODUCT_HUNT_DATA_DIR", "data")) / "worker_status.json"


def read_status() -> dict:
    try:
        return json.loads(STATUS_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {"status": "waiting", "message": "No worker status yet", "percent": 0}


def status_text() -> str:
    status = read_status()
    eta = status.get("eta_seconds")
    eta_text = f" · ETA {eta // 60}m" if isinstance(eta, int) else ""
    return f"{status.get('status', 'waiting').title()} · {status.get('percent', 0)}%{eta_text}"


def metric_text(status: dict) -> str:
    cpu = status.get("cpu_percent")
    ram = f"{status.get('ram_used_gb')}/{status.get('ram_total_gb')} GB" if status.get("ram_used_gb") is not None else "n/a"
    gpu = status.get("gpu_util_percent")
    vram = f"{status.get('vram_used_gb')}/{status.get('vram_total_gb')} GB" if status.get("vram_used_gb") is not None else "n/a"
    return f"CPU {cpu if cpu is not None else 'n/a'}% · RAM {ram} · GPU {gpu if gpu is not None else 'n/a'}% · VRAM {vram}"


def create_icon() -> Image.Image:
    image = Image.new("RGB", (64, 64), (35, 104, 178))
    draw = ImageDraw.Draw(image)
    draw.ellipse((8, 8, 56, 56), fill=(35, 104, 178), outline="white", width=3)
    draw.text((17, 22), "PH", fill="white")
    return image


def main() -> None:
    icon = pystray.Icon("product-hunt", create_icon(), "Product Hunt worker")

    def refresh() -> None:
        while icon.visible:
            status = read_status()
            icon.menu = pystray.Menu(
                pystray.MenuItem(status_text(), None, enabled=False),
                pystray.MenuItem(metric_text(status), None, enabled=False),
                pystray.MenuItem("Open status folder", lambda: os.startfile(STATUS_PATH.parent)),
                pystray.MenuItem("Exit", lambda: icon.stop()),
            )
            time.sleep(2)

    threading.Thread(target=refresh, daemon=True).start()
    icon.run()


if __name__ == "__main__":
    main()
