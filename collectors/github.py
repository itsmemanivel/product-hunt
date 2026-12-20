"""GitHub REST issue/discussion-style discovery collector."""

from __future__ import annotations

from typing import Any

from .base import CollectorContext, RateLimitedClient, SourcePolicy, document, response_json
from .config import CollectorConfig


class GitHubCollector:
    name = "github"
    policy = SourcePolicy(source=name, terms_url="https://docs.github.com/en/rest/about-the-rest-api/about-the-rest-api", min_interval_seconds=0.2, retention_hours=720)

    def __init__(self, config: CollectorConfig):
        self.config = config

    def collect(self, ctx: CollectorContext):
        if not self.config.github_token:
            ctx.notes.append("github skipped: GITHUB_TOKEN is required")
            return []
        client = RateLimitedClient(ctx.client, self.policy.min_interval_seconds)
        headers = {"Accept": "application/vnd.github+json", "Authorization": f"Bearer {self.config.github_token}", "User-Agent": ctx.policy.source}
        documents = []
        for query in self.config.github_queries:
            if len(documents) >= self.policy.max_items:
                break
            response = client.request("GET", "https://api.github.com/search/issues", headers=headers, params={"q": f"{query} is:issue", "sort": "updated", "order": "desc", "per_page": 50})
            for item in response_json(response, self.name).get("items", []):
                body = item.get("body") or ""
                text = "\n\n".join(filter(None, [item.get("title"), body]))
                if not text or not item.get("html_url"):
                    continue
                documents.append(document(
                    source=self.name,
                    url=item["html_url"],
                    title=item.get("title"),
                    author=(item.get("user") or {}).get("login"),
                    published_at=item.get("created_at"),
                    text=text,
                    metadata={"id": item.get("id"), "number": item.get("number"), "repository_url": item.get("repository_url"), "state": item.get("state"), "comments": item.get("comments"), "labels": [label.get("name") for label in item.get("labels", [])], "query": query},
                ))
        return documents
