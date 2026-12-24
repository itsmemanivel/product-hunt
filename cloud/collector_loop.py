"""Long-running VPS wrapper around the one-shot collector run."""

from __future__ import annotations

import os
import time
import dataclasses
from pathlib import Path

from collectors.config import CollectorConfig
from collectors.run_all import run


def main() -> None:
    interval = max(60, int(os.getenv("COLLECTOR_INTERVAL_SECONDS", "21600")))
    lock = Path("/run/product-hunt-collector.lock")

    # Each source family has its own due time. The loop wakes at the shorter
    # cadence, but only passes due sources to run(), so Reddit can run every
    # 12 hours while the review/G2-Capterra batch uses its own cadence.
    next_general_run = 0.0
    next_reddit_run = 0.0
    next_review_run = 0.0

    while True:
        now = time.time()
        config = CollectorConfig.from_env()
        reddit_interval = config.apify_reddit_interval_seconds
        review_interval = config.apify_review_interval_seconds
        review_sources = {"apify", "apify_g2", "apify_capterra"}
        review_enabled = bool(review_sources.intersection(config.enabled_sources))
        sources = []
        if now >= next_general_run:
            sources.extend(s for s in config.enabled_sources if s not in {"apify_reddit", *review_sources})
            next_general_run = now + interval
        if now >= next_reddit_run and "apify_reddit" in config.enabled_sources:
            sources.append("apify_reddit")
            next_reddit_run = now + reddit_interval
        if now >= next_review_run and review_enabled:
            # Keep the legacy `apify` source as the rotation slot. Explicit
            # actor names are also accepted but are normalized to that slot so
            # only one paid review actor runs per day.
            sources.append("apify")
            next_review_run = now + review_interval

        if sources:
            config = dataclasses.replace(config, enabled_sources=sources)
            if lock.is_file():
                import fcntl
                with lock.open("rb") as handle:
                    fcntl.flock(handle, fcntl.LOCK_EX)
                    run(config)
            else:
                run(config)

        time.sleep(max(60, min(interval, reddit_interval, review_interval)))


if __name__ == "__main__":
    main()
