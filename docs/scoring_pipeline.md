# Opportunity Scoring Pipeline

## Overview

The pipeline turns raw scraped text into ranked, evidence-backed opportunity reports. It runs
two independent engines (Ollama locally, Codex on DigitalOcean) plus a deterministic comparison
engine. The output is at most three published opportunities per run, plus a ranked candidates
list for manual triage.

---

## Scoring Dimensions (100 points total)

Each opportunity is scored across 9 dimensions. The total is the sum — there is no weighting
multiplier applied on top.

| Dimension | Max | What it measures |
|---|---|---|
| `demand` | 15 | Independent evidence from multiple sources that the problem is real |
| `frequency` | 10 | How often the problem occurs (daily vs. once a year) |
| `severity` | 10 | How painful it is when it occurs |
| `payment` | 20 | Evidence of existing spend or stated willingness to pay |
| `gap` | 10 | How poorly current solutions address it |
| `reach` | 15 | How easily the target customers can be found and acquired |
| `feasibility` | 10 | Whether a solo developer can build an MVP in 2–14 days |
| `recurring` | 5 | Whether the business model can generate recurring revenue |
| `interests` | 5 | Alignment with the builder's stated preferences |

`payment` carries the highest weight (20) because willingness to pay is the strongest
commercial signal. `demand` and `reach` are next (15 each) because even a painful problem
with no reachable customers is not a business.

### Score ranges

| Range | Meaning | Pipeline action |
|---|---|---|
| 80–100 | Strong evidence, publish if no rejection | Published in report |
| 50–79 | Interesting signal, needs more evidence | Candidates tier (manual triage) |
| Below 50 | Weak or insufficient evidence | Dropped from report |

Thresholds are env-driven: `PUBLISH_THRESHOLD=80`, `CANDIDATE_THRESHOLD=50`. Adjust them
based on the real score distribution after a few weeks of runs — do not leave 80 fixed
forever without checking whether any opportunities are actually reaching it.

---

## Rejection Gate (7 dimensions)

After scoring, every shortlisted opportunity passes through an adversarial reviewer whose
only job is to find reasons the idea is bad. Each dimension returns one of three verdicts:

| Verdict | Meaning | Blocks publication? |
|---|---|---|
| `pass` | Evidence supports the opportunity | No |
| `hold` | Insufficient evidence to decide | **No** |
| `reject` | Evidence contradicts the opportunity | **Yes** |

**Hold does not block publication.** Only `reject` disqualifies. This is intentional: for
early-stage signals, most dimensions will lack complete evidence. A `hold` means "we don't
know yet" — it should not kill an otherwise strong opportunity.

| Rejection dimension | What it checks |
|---|---|
| `free` | Whether free alternatives already fully solve the problem |
| `independence` | Whether complaints come from independent users (not one person) |
| `purchases` | Whether customers have demonstrated actual purchasing behaviour |
| `platform` | Whether a platform update could eliminate the opportunity overnight |
| `frequency` | Whether the problem occurs often enough to sustain a business |
| `acquisition` | Whether customer acquisition cost would be disproportionately high |
| `feature` | Whether the solution is merely a missing feature of an established product |

An opportunity is **disqualified** if any single dimension returns `reject`. It then moves
to the candidates tier (visible for manual triage) but is not published.

---

## Why the Pipeline Was Producing 0 Opportunities

Three bugs caused every run to return zero published opportunities. All were fixed and
committed in `8b8a2ea`.

### Bug 1 — Scoring normalization (llm.py)

**Problem:** The LLM sometimes returned integer scores like `1` for a dimension with
`maximum=15`. The old normalization treated any integer as "already on the 0–maximum scale"
but `round(1)` returned `1` correctly — the real bug was that `round(True)` and
`round(False)` returned `1` and `0` respectively, so boolean responses (`true`/`false` from
the model) silently scored as 1 point instead of 0. Meanwhile floats in range 0.0–1.0 were
supposed to be scaled but weren't being detected correctly, so a model returning `0.8`
scored as 0 (below the minimum clamp) instead of 12 out of 15.

**Fix:** Explicit type dispatch in `llm.py`:
```
bool or non-numeric  → 0
float in (0.0, 1.0)  → round(value × maximum)   # scale to points
int or other float   → round(value)              # already in points
result               → clamp to [0, maximum]
```

### Bug 2 — Hold treated as reject (schemas.py)

**Problem:** `review_disqualified(review)` returned `True` for any dimension that was not
`"pass"` — meaning `"hold"` blocked publication the same as `"reject"`. Since the model
almost always returns `"hold"` for dimensions where evidence is thin, every opportunity was
disqualified regardless of score.

**Fix:** `review_disqualified` now returns `True` only when at least one dimension equals
`"reject"` exactly:
```python
return any(data.get(dim) == "reject" for dim in REVIEW_DIMS)
```

### Bug 3 — Thresholds hardcoded and miscalibrated

**Problem:** `PUBLISH_THRESHOLD` was hardcoded to 80 inside multiple files with no way to
tune it without code changes. Early runs produce lower scores while the pipeline calibrates
— a fixed 80 meant nothing published even when the scoring was working.

**Fix:** Thresholds are now read from environment variables (`PUBLISH_THRESHOLD`,
`CANDIDATE_THRESHOLD`) with sensible defaults. Tune them in `.env` based on the actual score
distribution from the first few weeks of runs.

---

## Report Structure

Even when 0 opportunities clear the publish bar, the report always shows:

1. **Published opportunities** (score ≥ 80, no `reject` dimension) — full evidence report
2. **Top candidates** (score ≥ 50) — ranked list for manual triage, excluding already-published clusters

This means you always get signal from every run. If the published section is empty, check
the candidates tier — it shows what scored highest and why it didn't clear the bar (low
score or a `reject` dimension).

---

## Tuning Guide

After 4–6 weeks of runs, check the score distribution across all candidates:

- If most candidates score 40–60 → lower `CANDIDATE_THRESHOLD` to 40 to surface more
- If nothing ever reaches 80 → lower `PUBLISH_THRESHOLD` to 70 temporarily while calibrating
- If the same clusters appear week over week with consistent scores → the signal is real
- If scores are volatile week to week → increase data volume (more sources, more runs)

The thresholds in `requirements.md` (80–100 prioritise, 65–79 collect more evidence) are
the original design targets. Work toward them as the pipeline matures, not from day one.
