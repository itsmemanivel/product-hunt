from __future__ import annotations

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
