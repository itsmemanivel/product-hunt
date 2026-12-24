"""Deterministic cloud collector entrypoint.

The VPS runs this module on a schedule. It does not call an LLM. The resulting
JSONL batch is the input to the Windows Ollama/LangGraph worker.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import time
from pathlib import Path

import httpx

from product_hunt.schemas import ResearchBatch, SourceDocument
from product_hunt.storage import ArtifactStore, CloudJobStore, ObjectStorage

from .apple_store import AppleStoreCollector
from .apify_g2 import ApifyCollector
from .apify_reddit import RedditApifyCollector
from .base import CollectorContext, CollectorError
from .config import CollectorConfig
from .firecrawl import FirecrawlCollector
from .github import GitHubCollector
from .chrome_store import ChromeStoreCollector
from .product_hunt import ProductHuntCollector
from .reddit import RedditCollector
from .rss import RSSCollector


def build_collectors(config: CollectorConfig):
    review_name = "apify_g2"
    if config.apify_rotation_enabled:
        try:
            local_day = datetime.now(ZoneInfo(config.apify_rotation_timezone)).date()
        except Exception:
            local_day = datetime.now(timezone.utc).date()
        review_name = "apify_g2" if local_day.toordinal() % 2 == 0 else "apify_capterra"
    all_collectors = {
        "reddit": RedditCollector(config),
        "github": GitHubCollector(config),
        "product_hunt": ProductHuntCollector(config),
        "apple_store": AppleStoreCollector(config),
        "chrome_store": ChromeStoreCollector(config),
        "rss": RSSCollector(config),
        "firecrawl": FirecrawlCollector(config),
        "apify": ApifyCollector(config, name=review_name,
                                actor_id=config.apify_g2_actor_id if review_name == "apify_g2" else config.apify_capterra_actor_id,
                                input_payload=config.apify_g2_input if review_name == "apify_g2" else config.apify_capterra_input),
        "apify_g2": ApifyCollector(config, name="apify_g2", actor_id=config.apify_g2_actor_id, input_payload=config.apify_g2_input),
        "apify_capterra": ApifyCollector(config, name="apify_capterra", actor_id=config.apify_capterra_actor_id, input_payload=config.apify_capterra_input),
        "apify_reddit": RedditApifyCollector(config),
    }
    return [all_collectors[name] for name in config.enabled_sources if name in all_collectors]


def run(config: CollectorConfig | None = None) -> Path:
    config = config or CollectorConfig.from_env()
    root = Path(config.data_dir)
    raw_dir = root / "runs" / config.run_id / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    manifests = []
    all_documents: list[SourceDocument] = []
    event_store = None
    if os.getenv("DB_CONNECTION_STRING") or os.getenv("CLOUD_DATABASE_URL"):
        try:
            event_store = CloudJobStore()
            event_store.ensure_research_run(config.run_id)
            event_store.record_event(service="collector", event_type="run_started", run_id=config.run_id,
                                     payload={"enabled_sources": config.enabled_sources})
        except Exception:
            event_store = None
    with httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=True) as client:
        for collector in build_collectors(config):
            started_at = datetime.now(timezone.utc).isoformat()
            started_monotonic = time.monotonic()
            telemetry = None
            if os.getenv("DB_CONNECTION_STRING") or os.getenv("CLOUD_DATABASE_URL"):
                try:
                    telemetry = CloudJobStore()
                    telemetry.record_collector_source(
                        run_id=config.run_id, source=collector.name, status="running",
                        started_at=started_at,
                        actor_id=getattr(collector, "actor_id", None),
                    )
                except Exception as exc:
                    notes.append(f"telemetry unavailable for {collector.name}: {type(exc).__name__}")
            if not collector.policy.enabled:
                notes.append(f"{collector.name} disabled by policy")
                if telemetry:
                    telemetry.record_collector_source(
                        run_id=config.run_id, source=collector.name, status="skipped",
                        started_at=started_at, actor_id=getattr(collector, "actor_id", None),
                        notes=["disabled by policy"],
                    )
                continue
            ctx = CollectorContext(
                run_id=config.run_id,
                policy=collector.policy,
                client=client,
            )
            try:
                documents = collector.collect(ctx)
                path = raw_dir / f"{collector.name}.jsonl"
                with path.open("w", encoding="utf-8") as handle:
                    for item in documents:
                        handle.write(item.model_dump_json() + "\n")
                all_documents.extend(documents)
                manifests.append({"source": collector.name, "documents": len(documents), "path": str(path), "terms_url": collector.policy.terms_url})
                notes.extend(ctx.notes)
                if telemetry:
                    skipped = sum(1 for note in ctx.notes if "skipped" in note and "item" in note)
                    telemetry.record_collector_source(
                        run_id=config.run_id, source=collector.name, status="completed",
                        started_at=started_at, returned_items=len(documents) + skipped,
                        accepted_documents=len(documents), skipped_items=skipped,
                        actor_id=getattr(collector, "actor_id", None),
                        notes=ctx.notes,
                    )
                if event_store:
                    event_store.record_event(service="collector", event_type="source_completed",
                                             run_id=config.run_id, source=collector.name,
                                             payload={"accepted_documents": len(documents), "notes": ctx.notes})
            except (CollectorError, httpx.HTTPError, ValueError) as exc:
                notes.append(f"{collector.name} failed: {exc}")
                manifests.append({"source": collector.name, "documents": 0, "error": str(exc), "terms_url": collector.policy.terms_url})
                if telemetry:
                    telemetry.record_collector_source(
                        run_id=config.run_id, source=collector.name, status="failed",
                        started_at=started_at, actor_id=getattr(collector, "actor_id", None),
                        notes=ctx.notes if 'ctx' in locals() else [], error=str(exc),
                    )
                if event_store:
                    event_store.record_event(service="collector", event_type="source_failed",
                                             run_id=config.run_id, source=collector.name,
                                             severity="error", payload={"error": str(exc)})
    manifest = {"run_id": config.run_id, "non_commercial": True, "manifests": manifests, "notes": notes}
    manifest_path = root / "runs" / config.run_id / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    input_path = root / "runs" / config.run_id / "input.json"
    input_path.write_text(
        ResearchBatch(run_id=config.run_id, documents=all_documents).model_dump_json(indent=2),
        encoding="utf-8",
    )

    object_store = ObjectStorage()
    input_key = f"runs/{config.run_id}/input.json"
    manifest_key = f"runs/{config.run_id}/manifest.json"
    if object_store.enabled:
        object_store.upload_file(input_path, input_key)
        object_store.upload_file(manifest_path, manifest_key)
        for entry in manifests:
            source_path_value = entry.get("path")
            if not source_path_value:
                # Failed collectors have a manifest entry but no raw JSONL file.
                # Keep the failure in manifest.json without aborting the run.
                continue
            source_path = Path(source_path_value)
            object_store.upload_file(source_path, f"runs/{config.run_id}/raw/{source_path.name}")

    payload = {
        "run_id": config.run_id,
        "manifest": str(manifest_path),
        "input_path": str(input_path),
        "input_object": input_key if object_store.enabled else None,
        "manifest_object": manifest_key if object_store.enabled else None,
        "status": "ready_for_local_llm",
    }
    job_id = f"research:{config.run_id}"
    if object_store.enabled and (os.getenv("DB_CONNECTION_STRING") or os.getenv("CLOUD_DATABASE_URL")):
        dual = os.getenv("ENABLE_CODEX", "false").strip().lower() == "true"
        CloudJobStore().enqueue(job_id, config.run_id, payload, dual=dual)
    else:
        ArtifactStore(root).enqueue(job_id, payload)
    if event_store:
        event_store.record_event(service="collector", event_type="run_completed", run_id=config.run_id,
                                 payload={"documents": len(all_documents), "sources": len(manifests)})
    return manifest_path


def main() -> None:
    print(run())


if __name__ == "__main__":
    main()
