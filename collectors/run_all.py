"""Deterministic cloud collector entrypoint.

The VPS runs this module on a schedule. It does not call an LLM. The resulting
JSONL batch is the input to the Windows Ollama/LangGraph worker.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx

from product_hunt.schemas import ResearchBatch, SourceDocument
from product_hunt.storage import ArtifactStore, CloudJobStore, ObjectStorage

from .apple_store import AppleStoreCollector
from .apify import ApifyCollector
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
    all_collectors = {
        "reddit": RedditCollector(config),
        "github": GitHubCollector(config),
        "product_hunt": ProductHuntCollector(config),
        "apple_store": AppleStoreCollector(config),
        "chrome_store": ChromeStoreCollector(config),
        "rss": RSSCollector(config),
        "firecrawl": FirecrawlCollector(config),
        "apify": ApifyCollector(config),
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
    with httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=True) as client:
        for collector in build_collectors(config):
            if not collector.policy.enabled:
                notes.append(f"{collector.name} disabled by policy")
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
            except (CollectorError, httpx.HTTPError, ValueError) as exc:
                notes.append(f"{collector.name} failed: {exc}")
                manifests.append({"source": collector.name, "documents": 0, "error": str(exc), "terms_url": collector.policy.terms_url})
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
    return manifest_path


def main() -> None:
    print(run())


if __name__ == "__main__":
    main()
