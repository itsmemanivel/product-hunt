"""Long-running VPS wrapper around the one-shot collector run."""

from __future__ import annotations

import os
import time
from pathlib import Path

from collectors.run_all import run


def main() -> None:
    interval = max(60, int(os.getenv("COLLECTOR_INTERVAL_SECONDS", "21600")))
    lock = Path("/run/product-hunt-collector.lock")
    while True:
        if lock.is_file():
            import fcntl
            with lock.open("rb") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                run()
        else:
            run()
        time.sleep(interval)


if __name__ == "__main__":
    main()
