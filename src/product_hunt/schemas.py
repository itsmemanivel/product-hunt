from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field, HttpUrl


CommercialSignal = Literal[
    "annoyance", "wish", "alternative", "manual", "hired", "paid_unsolved",
    "would_pay", "paid_workaround", "unknown"
]


class SourceDocument(BaseModel):
    document_id: str = Field(default_factory=lambda: str(uuid4()))
    source: str
    source_url: HttpUrl | str
    published_at: str | None = None
    title: str | None = None
    author: str | None = None
    text: str
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, object] = Field(default_factory=dict)


class Observation(BaseModel):
    observation_id: str = Field(default_factory=lambda: str(uuid4()))
    cluster: str | None = None
    aliases: list[str] = Field(default_factory=list)
    kind: Literal["complaint", "alternative", "context"] = "complaint"
    actor: str | None = None
    independence_group: str | None = None
    problem: str | None = None
    customer_segment: str | None = None
    frequency: str | None = None
    reported_time_wasted_hours: float | None = None
    existing_workaround: str | None = None
    existing_spending_usd: float | None = None
    willingness_to_pay: Literal["unknown", "stated", "demonstrated", "declined"] = "unknown"
    severity: Literal["unknown", "low", "moderate", "high"] = "unknown"
    commercial_signal: CommercialSignal = "unknown"
    source: str
    source_url: str
    published_at: str | None = None
    evidence_quote: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class ClusterAssignment(BaseModel):
    observation_id: str
    cluster: str
    aliases: list[str] = Field(default_factory=list)
    rationale: str | None = None


class ClusterAssignments(BaseModel):
    assignments: list[ClusterAssignment] = Field(default_factory=list)


class Score(BaseModel):
    demand: int = Field(ge=0, le=15)
    frequency: int = Field(ge=0, le=10)
    severity: int = Field(ge=0, le=10)
    payment: int = Field(ge=0, le=20)
    gap: int = Field(ge=0, le=10)
    reach: int = Field(ge=0, le=15)
    feasibility: int = Field(ge=0, le=10)
    recurring: int = Field(ge=0, le=5)
    interests: int = Field(ge=0, le=5)

    @property
    def total(self) -> int:
        return sum(self.model_dump().values())


class RejectionReview(BaseModel):
    free: str = "hold"
    independence: str = "hold"
    purchases: str = "hold"
    platform: str = "hold"
    frequency: str = "hold"
    acquisition: str = "hold"
    feature: str = "hold"
    summary: str = ""


class Opportunity(BaseModel):
    cluster: str
    problem: str
    customer: str
    workaround: str | None = None
    gap: str | None = None
    channel: str | None = None
    mvp_days: int | None = None
    score: Score
    review: RejectionReview
    risk: str | None = None
    next_action: str | None = None
    supporting_observation_ids: list[str] = Field(default_factory=list)


class ResearchBatch(BaseModel):
    run_id: str = Field(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d-%H%M%S"))
    documents: list[SourceDocument] = Field(default_factory=list)


class ResearchState(BaseModel):
    run_id: str
    documents: list[SourceDocument] = Field(default_factory=list)
    observations: list[Observation] = Field(default_factory=list)
    opportunities: list[Opportunity] = Field(default_factory=list)
    candidates: list[Opportunity] = Field(default_factory=list)
    coverage_notes: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


# --- Shared gating helpers (used by both engines and the report) -------------
# Kept in one place so the Ollama graph, the Codex analyzer, and the report
# agree on how a score becomes a published opportunity or a candidate.

SCORE_KEYS: tuple[str, ...] = tuple(Score.model_fields)
# The seven adversarial rejection dimensions (everything on RejectionReview
# except the free-text ``summary``).
REVIEW_DIMS: tuple[str, ...] = tuple(k for k in RejectionReview.model_fields if k != "summary")

# Defaults preserve the original 80/100 publish bar; both are overridable so the
# bar can be calibrated against the real score distribution without code edits.
DEFAULT_PUBLISH_THRESHOLD = 80
DEFAULT_CANDIDATE_THRESHOLD = 50


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def publish_threshold() -> int:
    """Minimum total score (0-100) for an opportunity to be published."""
    return _env_int("PUBLISH_THRESHOLD", DEFAULT_PUBLISH_THRESHOLD)


def candidate_threshold() -> int:
    """Minimum total score (0-100) for an idea to count as a candidate worth triage."""
    return _env_int("CANDIDATE_THRESHOLD", DEFAULT_CANDIDATE_THRESHOLD)


def score_total(score: "Score | dict | None") -> int:
    """Total an opportunity score whether it is a Score model or a plain dict."""
    if isinstance(score, Score):
        return score.total
    if isinstance(score, dict):
        return sum(int(score.get(key, 0) or 0) for key in SCORE_KEYS)
    return 0


def review_disqualified(review: "RejectionReview | dict | None") -> bool:
    """A review disqualifies an idea only when a dimension is an explicit ``reject``.

    ``hold`` (evidence unavailable) is intentionally *not* disqualifying — the
    adversarial reviewer defaults to ``hold``, so requiring every dimension to be
    ``pass`` made publishing effectively impossible.
    """
    if isinstance(review, RejectionReview):
        data = review.model_dump()
    elif isinstance(review, dict):
        data = review
    else:
        return False
    return any(data.get(dim) == "reject" for dim in REVIEW_DIMS)
