"""Compare reviewed candidates from one immutable collection, without an LLM."""
from __future__ import annotations

import re

from .schemas import Opportunity, ResearchState


def _slug(value: str) -> str:
    return "-".join(re.findall(r"\w+", value.lower().replace("_", " ")))


# Shared evidence is the most reliable cross-engine signal, but one engine strips
# the signed query string from source URLs and the other keeps it, so raw-string
# comparison found no shared sources. Canonicalize both sides before matching.
def _canon_url(url: str) -> str:
    base = str(url).split("#", 1)[0].split("?", 1)[0]
    return base.rstrip("/")


# Minimum problem-text overlap (Jaccard over slug words) to pair two candidates
# that cite shared evidence. 0.5 was strict enough to reject genuine matches.
_MIN_PROBLEM_SIMILARITY = 0.34


def _candidates(report: dict) -> list[dict]:
    state = ResearchState.model_validate(report)
    urls = {o.observation_id: o.source_url for o in state.observations}
    published = {o.cluster for o in state.opportunities}
    candidates = report.get("candidates") or report.get("opportunities") or []
    rows = []
    for raw in candidates:
        item = Opportunity.model_validate(raw)
        score = item.score
        total = score.total if hasattr(score, "total") else sum(
            value for value in score.model_dump().values() if isinstance(value, (int, float))
        )
        rows.append({
            "cluster": item.cluster, "problem": item.problem, "customer": item.customer,
            "score": int(total), "published": item.cluster in published,
            "review": getattr(item.review, "summary", "") or "", "risk": item.risk,
            "sources": sorted({_canon_url(urls[i]) for i in item.supporting_observation_ids if i in urls}),
        })
    return rows


def compare(run_id: str, reports: dict[str, dict]) -> dict:
    if set(reports) != {"ollama", "codex"}:
        raise ValueError("Expected one report from each research engine")
    for engine, report in reports.items():
        if report.get("run_id") != run_id or report.get("engine") != engine:
            raise ValueError("Wrong run or engine in comparison")
    left, right = (_candidates(reports[key]) for key in ("ollama", "codex"))
    # Prefer stable job slugs; otherwise require both common evidence and similar problem text.
    pairs = []
    for i, a in enumerate(left):
        for j, b in enumerate(right):
            slug = _slug(a["cluster"])
            same = slug not in {"", "unknown", "unclustered"} and slug == _slug(b["cluster"])
            shared = set(a["sources"]) & set(b["sources"])
            words_a, words_b = (set(_slug(x["problem"]).split("-")) for x in (a, b))
            similarity = len(words_a & words_b) / len(words_a | words_b)
            if same or (shared and similarity >= _MIN_PROBLEM_SIMILARITY):
                pairs.append((same, len(shared), similarity, i, j))
    matched_left, matched_right = set(), set()
    matches = []
    for same, count, _, i, j in sorted(pairs, reverse=True):
        if i in matched_left or j in matched_right:
            continue
        matched_left.add(i)
        matched_right.add(j)
        a, b = left[i], right[j]
        delta = abs(a["score"] - b["score"])
        conflict = a["published"] != b["published"] or delta >= 20
        matches.append({
            "ollama": a, "codex": b, "score_gap": delta, "shared_sources": count,
            "basis": "slug" if same else "evidence and problem",
            "decision": "disagreement" if conflict else "agreement" if a["published"] else "both held",
        })
    return {
        "run_id": run_id, "engine": "comparison", "matches": matches,
        "ollama_only": [item for i, item in enumerate(left) if i not in matched_left],
        "codex_only": [item for j, item in enumerate(right) if j not in matched_right],
        "coverage": {key: len(report.get("errors", [])) for key, report in reports.items()},
    }


def render_comparison(data: dict) -> str:
    lines = [f"# Consolidated research: {data['run_id']}", "",
             "Agreement is not independent market validation. Check the sources before acting.",
             f"Processing errors by engine: {data['coverage']}", ""]

    def describe(engine, row):
        status = "published" if row["published"] else "not shortlisted"
        lines.extend([f"- **{engine} {row['score']}/100** ({status}): {row['problem']}",
                      f"  - Customer: {row['customer']}; risk: {row['risk'] or 'unknown'}",
                      f"  - Review: {row['review'] or 'no summary'}"])
        lines.extend(f"  - {url}" for url in row["sources"])

    lines.append(f"## Matches ({len(data['matches'])})")
    for match in data["matches"]:
        lines.extend(["", f"### {match['decision'].title()} — {match['ollama']['cluster']}",
                      f"Gap: {match['score_gap']} points; shared sources: {match['shared_sources']}; "
                      f"matched by {match['basis']}."])
        describe("Ollama", match["ollama"])
        describe("ChatGPT / Codex", match["codex"])
    for name in ("ollama", "codex"):
        rows = data[f"{name}_only"]
        lines.append(f"\n## {name.title()} only ({len(rows)})")
        for row in rows:
            describe(name.title(), row)
    return "\n".join(lines) + "\n"
