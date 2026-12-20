"""Shared contracts for deterministic source collectors.

Collectors are intentionally not LLM agents.  They are policy-bounded adapters
that fetch permitted data, preserve provenance, and return ``SourceDocument``
records for the local LangGraph analysis workflow.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Protocol

import httpx

from product_hunt.schemas import SourceDocument


class CollectorError(RuntimeError):
    """A source collector could not complete within its policy boundary."""


@dataclass(frozen=True)
class SourcePolicy:
    source: str
    terms_url: str
    enabled: bool = True
    non_commercial: bool = True
    max_items: int = 100
    min_interval_seconds: float = 0.5
    allow_raw_storage: bool = True
    retention_hours: int = 48


@dataclass
class CollectorContext:
    run_id: str
    policy: SourcePolicy
    client: httpx.Client
    notes: list[str] = field(default_factory=list)

    def check_item_budget(self, current_count: int) -> None:
        if current_count >= self.policy.max_items:
            raise CollectorError(
                f"{self.policy.source}: item budget exceeded ({self.policy.max_items})"
            )


class Collector(Protocol):
    name: str
    policy: SourcePolicy

    def collect(self, ctx: CollectorContext) -> list[SourceDocument]:
        ...


class RateLimitedClient:
    """Small synchronous client wrapper with a per-source request delay."""

    def __init__(self, client: httpx.Client, min_interval_seconds: float):
        self.client = client
        self.min_interval_seconds = max(0.0, min_interval_seconds)
        self._last_request = 0.0

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.min_interval_seconds:
            time.sleep(self.min_interval_seconds - elapsed)
        response = self.client.request(method, url, **kwargs)
        self._last_request = time.monotonic()
        if response.status_code == 429:
            raise CollectorError(f"rate limited by source: {url}")
        response.raise_for_status()
        return response


def response_json(response: httpx.Response, source: str) -> Any:
    try:
        return response.json()
    except json.JSONDecodeError as exc:
        raise CollectorError(f"{source}: response was not valid JSON") from exc


def document(
    *,
    source: str,
    url: str,
    text: str,
    title: str | None = None,
    author: str | None = None,
    published_at: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> SourceDocument:
    """Build a provenance-preserving document and reject empty evidence."""

    cleaned = (text or "").strip()
    if not cleaned:
        raise CollectorError(f"{source}: empty source document for {url}")
    return SourceDocument(
        source=source,
        source_url=url,
        title=title,
        author=author,
        published_at=published_at,
        text=cleaned,
        metadata=metadata or {},
    )


def first_nonempty(values: Iterable[Any]) -> str | None:
    for value in values:
        if value is not None and str(value).strip():
            return str(value).strip()
    return None
