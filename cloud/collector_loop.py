"""Long-running VPS wrapper around the one-shot collector run."""

from __future__ import annotations

import dataclasses
import os
import time
from pathlib import Path

from collectors.config import CollectorConfig
from collectors.run_all import run


def main() -> None:
    interval = max(60, int(os.getenv("COLLECTOR_INTERVAL_SECONDS", "21600")))
    lock = Path("/run/product-hunt-collector.lock")

    # Reddit Apify runs on its own cadence (default 12 h) so it can consume the
    # full $5 free credit of its dedicated account without affecting how often
    # other collectors fire. last_reddit_run=0 ensures it runs on the first tick.
    last_reddit_run = 0.0

    while True:
        now = time.time()
        config = CollectorConfig.from_env()
        reddit_interval = config.apify_reddit_interval_seconds

        if now - last_reddit_run < reddit_interval:
            sources = [s for s in config.enabled_sources if s != "apify_reddit"]
            config = dataclasses.replace(config, enabled_sources=sources)
        else:
            last_reddit_run = now

        if lock.is_file():
            import fcntl
            with lock.open("rb") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX)
                run(config)
        else:
            run(config)

        time.sleep(interval)


if __name__ == "__main__":
    main()
