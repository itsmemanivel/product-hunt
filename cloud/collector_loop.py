"""Long-running VPS wrapper around the one-shot collector run."""

from __future__ import annotations

import os
import time

from collectors.run_all import run


def main() -> None:
    interval = max(60, int(os.getenv("COLLECTOR_INTERVAL_SECONDS", "3600")))
    while True:
        run()
        time.sleep(interval)


if __name__ == "__main__":
    main()
