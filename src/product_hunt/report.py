from __future__ import annotations

from datetime import date


def render_markdown(result: dict) -> str:
    opportunities = result.get("opportunities", [])[:3]
    lines = [f"# Product opportunity report — {date.today().isoformat()}", ""]
    if not opportunities:
        lines.extend([
            "## 0 opportunities for human validation",
            "",
            "No candidate passed the score and independent rejection gates in this run.",
            "",
        ])
        return "\n".join(lines)

    lines.append(f"## {len(opportunities)} opportunities for human validation")
    lines.append("")
    for index, item in enumerate(opportunities, start=1):
        score = item.get("score", {})
        total = sum(score.get(key, 0) for key in ("demand", "frequency", "severity", "payment", "gap", "reach", "feasibility", "recurring", "interests"))
        lines.extend([
            f"### {index}. {item.get('problem', 'Untitled opportunity')}",
            f"- **Cluster:** `{item.get('cluster', 'unknown')}`",
            f"- **Target customer:** {item.get('customer') or 'unknown'}",
            f"- **Opportunity score:** {total}/100",
            f"- **MVP estimate:** {item.get('mvp_days') or 'unknown'} days",
            f"- **Current workaround:** {item.get('workaround') or 'unknown'}",
            f"- **Competitor gap:** {item.get('gap') or 'unknown'}",
            f"- **Biggest risk:** {item.get('risk') or 'unknown'}",
            f"- **Next action:** {item.get('next_action') or 'unknown'}",
            "",
        ])
    return "\n".join(lines)
