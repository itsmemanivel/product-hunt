"""Chrome Web Store reviews for configured publisher-owned items."""

from __future__ import annotations

from .base import CollectorContext, SourcePolicy, document, response_json
from .config import CollectorConfig


class ChromeStoreCollector:
    name = "chrome_store"
    policy = SourcePolicy(source=name, terms_url="https://developer.chrome.com/docs/webstore/api/reference/rest", min_interval_seconds=0.5, retention_hours=720)

    def __init__(self, config: CollectorConfig):
        self.config = config

    def collect(self, ctx: CollectorContext):
        if not self.config.chrome_token or not self.config.chrome_publisher_id or not self.config.chrome_item_ids:
            ctx.notes.append("chrome_store skipped: CHROME_WEBSTORE_TOKEN, CHROME_PUBLISHER_ID, and CHROME_ITEM_IDS are required")
            return []
        documents = []
        headers = {"Authorization": f"Bearer {self.config.chrome_token}", "User-Agent": ctx.policy.source}
        for item_id in self.config.chrome_item_ids:
            response = ctx.client.get(
                f"https://chromewebstore.googleapis.com/v2/publishers/{self.config.chrome_publisher_id}/items/{item_id}:fetchReviews",
                headers=headers,
            )
            response.raise_for_status()
            payload = response_json(response, self.name)
            reviews = payload.get("reviews", payload.get("items", []))
            for review in reviews:
                attrs = review.get("attributes", review)
                text = attrs.get("text") or attrs.get("reviewText") or attrs.get("body")
                if not text:
                    continue
                documents.append(document(
                    source=self.name,
                    url=f"https://chromewebstore.google.com/detail/{item_id}",
                    title=attrs.get("title") or f"Chrome Web Store review for {item_id}",
                    author=attrs.get("authorName") or attrs.get("author"),
                    published_at=attrs.get("date") or attrs.get("createdAt"),
                    text=text,
                    metadata={"item_id": item_id, "publisher_id": self.config.chrome_publisher_id, "rating": attrs.get("rating"), "owned_item_only": True},
                ))
        return documents[: self.policy.max_items]
