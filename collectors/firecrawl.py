"""Firecrawl Search collector for targeted public-web discovery."""

from __future__ import annotations

from .base import CollectorContext, SourcePolicy, document, response_json
from .config import CollectorConfig


class FirecrawlCollector:
    name = "firecrawl"
    policy = SourcePolicy(source=name, terms_url="https://docs.firecrawl.dev/introduction", min_interval_seconds=1.0, retention_hours=168)

    def __init__(self, config: CollectorConfig):
        self.config = config

    def collect(self, ctx: CollectorContext):
        if not self.config.firecrawl_api_key:
            ctx.notes.append("firecrawl skipped: FIRECRAWL_API_KEY is required")
            return []
        documents = []
        for query in self.config.firecrawl_queries:
            if len(documents) >= self.policy.max_items:
                break
            body = {"query": query, "limit": self.config.firecrawl_limit}
            # Scraping each result costs far more credits than search alone. On
            # the free tier, default to search-only (titles + snippets already
            # carry a lot of the signal); set FIRECRAWL_SCRAPE=true to opt in.
            if self.config.firecrawl_scrape:
                body["scrapeOptions"] = {"formats": ["markdown"]}
            response = ctx.client.post(
                "https://api.firecrawl.dev/v2/search",
                headers={"Authorization": f"Bearer {self.config.firecrawl_api_key}", "Content-Type": "application/json"},
                json=body,
            )
            response.raise_for_status()
            payload = response_json(response, self.name)
            results = payload.get("data", payload.get("results", []))
            if isinstance(results, dict):
                results = results.get("web", results.get("results", []))
            if not isinstance(results, list):
                results = []
            for item in results:
                if not isinstance(item, dict):
                    continue
                url = item.get("url") or item.get("metadata", {}).get("sourceURL")
                markdown = item.get("markdown") or item.get("description") or item.get("snippet")
                if not url or not markdown:
                    continue
                documents.append(document(source=self.name, url=url, title=item.get("title"), text=markdown, published_at=item.get("metadata", {}).get("publishedTime"), metadata={"query": query, "status_code": item.get("metadata", {}).get("statusCode")}))
        return documents
