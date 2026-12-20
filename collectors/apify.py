"""Optional Apify Actor adapter for G2/Capterra enrichment."""

from __future__ import annotations

from .base import CollectorContext, SourcePolicy, document, response_json
from .config import CollectorConfig


class ApifyCollector:
    name = "apify_reviews"
    policy = SourcePolicy(source=name, terms_url="https://docs.apify.com/api/v2", min_interval_seconds=1.0, retention_hours=168)

    def __init__(self, config: CollectorConfig):
        self.config = config

    def collect(self, ctx: CollectorContext):
        if not self.config.apify_token or not self.config.apify_actor_id:
            ctx.notes.append("apify_reviews skipped: APIFY_TOKEN and APIFY_ACTOR_ID are required")
            return []
        url = f"https://api.apify.com/v2/acts/{self.config.apify_actor_id}/run-sync-get-dataset-items"
        response = ctx.client.post(url, params={"token": self.config.apify_token, "format": "json"}, json=self.config.apify_input)
        response.raise_for_status()
        payload = response_json(response, self.name)
        rows = payload if isinstance(payload, list) else payload.get("data", [])
        documents = []
        for row in rows[: self.policy.max_items]:
            if not isinstance(row, dict):
                continue
            url = row.get("url") or row.get("productUrl") or row.get("reviewUrl")
            text = "\n\n".join(str(row.get(key)) for key in ("productName", "title", "pros", "cons", "description", "pricing") if row.get(key))
            if url and text:
                documents.append(document(source=self.name, url=url, title=row.get("productName") or row.get("title"), text=text, author=row.get("reviewerName"), published_at=row.get("publishedAt"), metadata={"provider": "apify", "actor_id": self.config.apify_actor_id, "raw": row}))
        return documents
