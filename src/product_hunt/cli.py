from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Callable

from .graph import build_graph
from .report import render_markdown
from .schemas import ResearchBatch
from .storage import ArtifactStore


def run_batch(
    input_path: str,
    output_path: str | None = None,
    progress_callback: Callable[[str, int, int, str], None] | None = None,
) -> Path:
    batch = ResearchBatch.model_validate_json(Path(input_path).read_text(encoding="utf-8"))
    if progress_callback:
        progress_callback("load", 0, len(batch.documents), f"Loaded {len(batch.documents)} documents")
    graph = build_graph(
        checkpoint_path=Path(os.getenv("PRODUCT_HUNT_DATA_DIR", "data")) / "checkpoints.sqlite3",
        progress_callback=progress_callback,
    )
    result = graph.invoke(
        {"run_id": batch.run_id, "documents": [d.model_dump() for d in batch.documents]},
        config={"configurable": {"thread_id": batch.run_id}},
    )
    store = ArtifactStore()
    target = output_path or f"reports/{batch.run_id}.json"
    json_path = store.write_json(target, result)
    report_path = store.root / "reports" / f"{batch.run_id}.md"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_markdown(result), encoding="utf-8")
    return json_path


def main() -> None:
    parser = argparse.ArgumentParser(prog="product-hunt")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Run a local LangGraph research batch")
    run.add_argument("input", help="JSON batch containing source documents")
    run.add_argument("--output")
    args = parser.parse_args()
    if args.command == "run":
        print(run_batch(args.input, args.output))
