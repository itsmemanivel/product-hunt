"""Optional Apify Actor adapter for G2/Capterra enrichment."""

from __future__ import annotations

from .base import CollectorContext, SourcePolicy, document, response_json
from .config import CollectorConfig


class ApifyCollector:
    policy = SourcePolicy(source="apify_reviews", terms_url="https://docs.apify.com/api/v2", min_interval_seconds=1.0, retention_hours=168)

    def __init__(self, config: CollectorConfig, *, name: str, actor_id: str | None, input_payload: dict):
        self.config = config
        self.name = name
        self.policy = SourcePolicy(source=name, terms_url="https://docs.apify.com/api/v2", min_interval_seconds=1.0, retention_hours=168)
        self.actor_id = actor_id
        self.input_payload = input_payload

    def collect(self, ctx: CollectorContext):
        token = self.config.apify_g2_capterra_token
        if not token or not self.actor_id:
            ctx.notes.append(f"{self.name} skipped: shared G2/Capterra token and actor ID are required")
            return []
        url = f"https://api.apify.com/v2/acts/{self.actor_id}/run-sync-get-dataset-items"
        response = ctx.client.post(url, params={"token": token, "format": "json"}, json=self.input_payload)
        response.raise_for_status()
        payload = response_json(response, self.name)
        rows = payload if isinstance(payload, list) else payload.get("data", [])
        documents = []
        skipped = 0
        metadata_rows = 0
        unexpected_domains = set()
        for row in rows[: self.policy.max_items]:
            if not isinstance(row, dict):
                continue
            url = row.get("url") or row.get("productUrl") or row.get("reviewUrl")
            if row.get("rowType") and str(row.get("rowType")).lower() not in {"review", "reviews", "review_item"}:
                metadata_rows += 1
                continue
            text = "\n\n".join(str(row.get(key)) for key in (
                "productName", "title", "pros", "cons", "description", "pricing",
                "review", "reviewText", "comments", "content", "problemsSolved",
                "recommendations", "reasonsForChoosing", "reasonsForSwitching",
            ) if row.get(key))
            # A generic crawler can return only URL/title records. Those are
            # navigation metadata, not evidence for the research pipeline.
            if len(text.strip()) < 80 or not any(row.get(key) for key in ("pros", "cons", "review", "reviewText", "content", "description")):
                skipped += 1
                continue
            if url and text:
                if "g2.com" not in url and "capterra.com" not in url:
                    unexpected_domains.add(url.split("/", 3)[2] if "://" in url else url)
                documents.append(document(source=self.name, url=url, title=row.get("productName") or row.get("title"), text=text, author=row.get("reviewerName"), published_at=row.get("publishedAt"), metadata={"provider": "apify", "actor_id": self.actor_id, "raw": row}))
        if skipped:
            ctx.notes.append(f"apify_reviews skipped {skipped} metadata-only item(s)")
        if metadata_rows:
            ctx.notes.append(f"apify_reviews skipped {metadata_rows} metadata/catalog row(s)")
        if unexpected_domains:
            ctx.notes.append(f"apify_reviews returned non-G2/Capterra domains: {', '.join(sorted(unexpected_domains))}")
        return documents
