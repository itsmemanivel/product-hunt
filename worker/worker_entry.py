from __future__ import annotations

import contextlib
import os
import time
import traceback
from pathlib import Path


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]
    log_directory = project_root / "logs"
    log_directory.mkdir(parents=True, exist_ok=True)
    log_path = log_directory / "worker.log"
    # The scheduled entrypoint must never inherit a one-shot test setting.
    os.environ["WORKER_ONCE"] = "false"
    from worker.windows_worker import main as run_worker

    # Line buffering makes progress and failures visible immediately while
    # the long-running worker remains alive. If an unexpected exception gets
    # past the worker's job-level handling, restart the loop after logging it.
    with log_path.open("a", encoding="utf-8", buffering=1) as log_file:
        with contextlib.redirect_stdout(log_file), contextlib.redirect_stderr(log_file):
            while True:
                try:
                    run_worker()
                except Exception as exc:
                    print(f"worker loop crashed: {type(exc).__name__}: {exc}", flush=True)
                    traceback.print_exc()
                    time.sleep(5)


if __name__ == "__main__":
    main()
