from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from .llm import LocalOllama
from .requirements_profile import RESEARCH_POLICY
from .schemas import (
    ClusterAssignments,
    Observation,
    Opportunity,
    Score,
    RejectionReview,
    publish_threshold,
    review_disqualified,
    score_total,
)


class GraphState(TypedDict, total=False):
    run_id: str
    documents: list[dict]
    observations: list[dict]
    opportunities: list[dict]
    candidates: list[dict]
    coverage_notes: list[str]
    errors: list[str]


def build_graph(
    llm: LocalOllama | None = None,
    checkpoint_path: str | Path | None = None,
    progress_callback: Callable[[str, int, int, str], None] | None = None,
):
    model = llm or LocalOllama()

    def report(stage: str, completed: int, total: int, message: str) -> None:
        if progress_callback:
            progress_callback(stage, completed, total, message)

    def extract(state: GraphState) -> dict:
        observations: list[dict] = []
        errors: list[str] = list(state.get("errors", []))
        documents = state.get("documents", [])
        report("extract", 0, len(documents), "Starting evidence extraction")
        for index, document in enumerate(documents, start=1):
            try:
                result = model.structured(
                    Observation,
                    RESEARCH_POLICY + "\n\nExtract one evidence record from this source. Never infer missing facts; use null or unknown. Keep the exact quote short and contiguous.",
                    document,
                )
                # Preserve shared source identities for cross-engine comparison.
                record = result.model_dump()
                if document.get("document_id"):
                    record["observation_id"] = document["document_id"]
                record["source_url"] = str(document["source_url"])
                record["source"] = document["source"]
                observations.append(record)
            except Exception as exc:
                source = document.get("source", "unknown")
                document_id = document.get("document_id", "unknown")
                errors.append(f"extract skipped {source}/{document_id}: {type(exc).__name__}")
            report("extract", index, len(documents), f"Extracted {index}/{len(documents)} documents")
        return {"observations": observations, "errors": errors}

    def cluster(state: GraphState) -> dict:
        observations = state.get("observations", [])
        if not observations:
            return {"observations": []}
        report("cluster", 0, 1, "Clustering observations")
        assignments = model.structured(
            ClusterAssignments,
            "Group observations only when they describe the same customer job, trigger, failure, workaround, and desired outcome. Use stable lowercase hyphenated job slugs. Keep distinct businesses separate.",
            observations,
        )
        by_id = {item.get("observation_id"): item for item in observations}
        for assignment in assignments.assignments:
            item = by_id.get(assignment.observation_id)
            if item:
                item["cluster"] = assignment.cluster
                item["aliases"] = assignment.aliases
        report("cluster", 1, 1, "Observation clustering complete")
        return {"observations": list(by_id.values())}

    def score(state: GraphState) -> dict:
        opportunities: list[dict] = []
        by_cluster: dict[str, list[dict]] = {}
        for item in state.get("observations", []):
            if item.get("problem"):
                by_cluster.setdefault(item.get("cluster") or "unclustered", []).append(item)
        clusters = list(by_cluster.items())
        report("score", 0, len(clusters), "Scoring opportunities")
        for index, (cluster_name, items) in enumerate(clusters, start=1):
            opportunity = model.structured(
                Opportunity,
                    RESEARCH_POLICY + "\n\nCreate one evidence-backed opportunity. Score only supported evidence. Keep unknown facts null. The rejection review must remain hold until the adversarial node runs.",
                {"cluster": cluster_name, "observations": items, "review": RejectionReview().model_dump(), "score": Score(demand=0, frequency=0, severity=0, payment=0, gap=0, reach=0, feasibility=0, recurring=0, interests=0).model_dump()},
            )
            record = opportunity.model_dump()
            record["cluster"] = cluster_name
            record["supporting_observation_ids"] = [item["observation_id"] for item in items]
            opportunities.append(record)
            report("score", index, len(clusters), f"Scored {index}/{len(clusters)} opportunity clusters")
        return {"opportunities": opportunities}

    def reject(state: GraphState) -> dict:
        updated: list[dict] = []
        errors: list[str] = list(state.get("errors", []))
        opportunities = state.get("opportunities", [])
        report("review", 0, len(opportunities), "Running rejection reviews")
        for index, item in enumerate(opportunities, start=1):
            try:
                review = model.structured(
                    RejectionReview,
                    RESEARCH_POLICY + "\n\nYour sole responsibility is to disprove this opportunity. Identify free substitutes, duplicate evidence, weak purchase signals, platform risk, low frequency, acquisition difficulty, and feature commoditization. Use hold when evidence is unavailable.",
                    {"opportunity": item, "documents": state.get("documents", []), "observations": state.get("observations", [])},
                )
            except Exception as exc:
                review = RejectionReview(summary="Review unavailable; held for manual review.")
                errors.append(f"rejection review skipped: {type(exc).__name__}")
            item["review"] = review.model_dump()
            updated.append(item)
            report("review", index, len(opportunities), f"Reviewed {index}/{len(opportunities)} opportunities")
        return {"opportunities": updated, "errors": errors}

    def publish(state: GraphState) -> dict:
        # Annotate every scored opportunity, then split into a strict publish
        # tier and the full ranked funnel. "candidates" keeps the complete,
        # score-sorted set so the report and the cross-engine comparison can
        # always surface the strongest signals — even when none clear the bar.
        scored: list[dict] = []
        for item in state.get("opportunities", []):
            item["total_score"] = score_total(item.get("score", {}))
            item["disqualified"] = review_disqualified(item.get("review", {}))
            scored.append(item)
        scored.sort(key=lambda it: it["total_score"], reverse=True)
        threshold = publish_threshold()
        opportunities = [
            item for item in scored
            if item["total_score"] >= threshold and not item["disqualified"]
        ]
        return {"opportunities": opportunities[:3], "candidates": scored}

    graph = StateGraph(GraphState)
    graph.add_node("extract", extract)
    graph.add_node("cluster", cluster)
    graph.add_node("score", score)
    graph.add_node("reject", reject)
    graph.add_node("publish", publish)
    graph.add_edge(START, "extract")
    graph.add_edge("extract", "cluster")
    graph.add_edge("cluster", "score")
    graph.add_edge("score", "reject")
    graph.add_edge("reject", "publish")
    graph.add_edge("publish", END)
    if checkpoint_path:
        from langgraph.checkpoint.sqlite import SqliteSaver

        path = Path(checkpoint_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, check_same_thread=False)
        checkpointer = SqliteSaver(connection)
        checkpointer.setup()
        return graph.compile(checkpointer=checkpointer)
    return graph.compile()
