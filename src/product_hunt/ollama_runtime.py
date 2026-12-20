from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

load_dotenv()


def ollama_base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")


def is_ready() -> bool:
    try:
        response = httpx.get(f"{ollama_base_url()}/api/tags", timeout=2.0)
        return response.is_success
    except httpx.HTTPError:
        return False


def find_ollama_executable() -> str | None:
    configured = os.getenv("OLLAMA_EXE")
    candidates = [
        configured,
        shutil.which("ollama"),
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
        r"C:\Program Files\Ollama\ollama.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def ensure_ollama(timeout_seconds: int | None = None) -> None:
    """Start Ollama if needed and wait until its local API is ready.

    Ollama chooses GPU placement automatically. The environment defaults below
    limit concurrency so one research run does not unnecessarily compete for VRAM.
    """
    if is_ready():
        return

    executable = find_ollama_executable()
    if not executable:
        raise RuntimeError(
            "Ollama is not running and ollama.exe was not found. Install Ollama or set OLLAMA_EXE."
        )

    environment = os.environ.copy()
    environment.setdefault("OLLAMA_NUM_PARALLEL", "1")
    environment.setdefault("OLLAMA_MAX_LOADED_MODELS", "1")
    subprocess.Popen(
        [executable, "serve"],
        env=environment,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )

    timeout = timeout_seconds or int(os.getenv("OLLAMA_STARTUP_TIMEOUT_SECONDS", "60"))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_ready():
            return
        time.sleep(1)
    raise TimeoutError(f"Ollama did not become ready within {timeout} seconds")
