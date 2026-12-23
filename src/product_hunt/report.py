from __future__ import annotations

from datetime import date

from .schemas import REVIEW_DIMS, candidate_threshold, publish_threshold, score_total


def _total(item: dict) -> int:
    return item.get("total_score", score_total(item.get("score", {})))


def _tier(total: int, publish_min: int, candidate_min: int) -> str:
    if total >= publish_min:
        return "publish"
    if total >= candidate_min:
        return "candidate"
    return "weak signal"


def _render_opportunity(index: int, item: dict) -> list[str]:
    return [
        f"### {index}. {item.get('problem', 'Untitled opportunity')}",
        f"- **Cluster:** `{item.get('cluster', 'unknown')}`",
        f"- **Target customer:** {item.get('customer') or 'unknown'}",
        f"- **Opportunity score:** {_total(item)}/100",
        f"- **MVP estimate:** {item.get('mvp_days') or 'unknown'} days",
        f"- **Current workaround:** {item.get('workaround') or 'unknown'}",
        f"- **Competitor gap:** {item.get('gap') or 'unknown'}",
        f"- **Biggest risk:** {item.get('risk') or 'unknown'}",
        f"- **Next action:** {item.get('next_action') or 'unknown'}",
        "",
    ]


def _why_held(item: dict, total: int, publish_min: int) -> str:
    review = item.get("review") or {}
    flags = [dim for dim in REVIEW_DIMS if isinstance(review, dict) and review.get(dim) == "reject"]
    if flags:
        return f"rejection review flagged: {', '.join(flags)}"
    if total < publish_min:
        return f"below the {publish_min}/100 publish bar"
    return "held for more evidence"


def _render_candidate(item: dict, publish_min: int, candidate_min: int) -> list[str]:
    total = _total(item)
    review = item.get("review") or {}
    summary = review.get("summary") if isinstance(review, dict) else ""
    return [
        f"### {item.get('problem', 'Untitled')} — {total}/100 ({_tier(total, publish_min, candidate_min)})",
        f"- **Cluster:** `{item.get('cluster', 'unknown')}`",
        f"- **Target customer:** {item.get('customer') or 'unknown'}",
        f"- **Why not published:** {_why_held(item, total, publish_min)}",
        f"- **Review note:** {summary or 'none'}",
        f"- **Biggest risk:** {item.get('risk') or 'unknown'}",
        f"- **Next action:** {item.get('next_action') or 'unknown'}",
        "",
    ]


def render_markdown(result: dict) -> str:
    publish_min, candidate_min = publish_threshold(), candidate_threshold()
    opportunities = (result.get("opportunities") or [])[:3]
    candidates = result.get("candidates") or []
    lines = [f"# Product opportunity report — {date.today().isoformat()}", ""]

    if opportunities:
        lines.append(f"## {len(opportunities)} opportunities for human validation")
        lines.append("")
        for index, item in enumerate(opportunities, start=1):
            lines.extend(_render_opportunity(index, item))
    else:
        lines.extend([
            "## 0 opportunities cleared the publish bar",
            "",
            f"No candidate reached {publish_min}/100 with a clean rejection review this run. "
            "The strongest signals are listed below for manual triage — treat them as leads, "
            "not validated opportunities.",
            "",
        ])

    # Always surface the funnel so strong-but-unpublished ideas stay visible
    # instead of collapsing to a bare "0". Skip anything already published above.
    published_clusters = {item.get("cluster") for item in opportunities}
    ranked = sorted(
        (item for item in candidates if item.get("cluster") not in published_clusters),
        key=_total,
        reverse=True,
    )
    if ranked:
        lines.append(f"## Top candidates ({min(5, len(ranked))} of {len(ranked)})")
        lines.append("")
        for item in ranked[:5]:
            lines.extend(_render_candidate(item, publish_min, candidate_min))

    return "\n".join(lines)
