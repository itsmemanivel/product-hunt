"""Apple App Store Connect reviews for apps owned by the configured account."""

from __future__ import annotations

from .base import CollectorContext, SourcePolicy, document, response_json
from .config import CollectorConfig


class AppleStoreCollector:
    name = "apple_store"
    policy = SourcePolicy(source=name, terms_url="https://developer.apple.com/documentation/appstoreconnectapi/customer-reviews", min_interval_seconds=0.5, retention_hours=720)

    def __init__(self, config: CollectorConfig):
        self.config = config

    def collect(self, ctx: CollectorContext):
        if not self.config.apple_jwt or not self.config.apple_app_ids:
            ctx.notes.append("apple_store skipped: APPLE_APPSTORE_CONNECT_JWT and APPLE_APP_IDS are required")
            return []
        documents = []
        for app_id in self.config.apple_app_ids:
            response = ctx.client.get(
                f"https://api.appstoreconnect.apple.com/v1/apps/{app_id}/customerReviews",
                headers={"Authorization": f"Bearer {self.config.apple_jwt}", "User-Agent": ctx.policy.source},
                params={"limit": 50, "sort": "-createdDate"},
            )
            response.raise_for_status()
            for item in response_json(response, self.name).get("data", []):
                attrs = item.get("attributes", {})
                text = "\n\n".join(filter(None, [attrs.get("title"), attrs.get("body")]))
                if not text:
                    continue
                documents.append(document(
                    source=self.name,
                    url=f"https://api.appstoreconnect.apple.com/v1/apps/{app_id}/customerReviews/{item.get('id', '')}",
                    title=attrs.get("title"),
                    author=attrs.get("reviewerNickname"),
                    published_at=attrs.get("createdDate"),
                    text=text,
                    metadata={"app_id": app_id, "review_id": item.get("id"), "rating": attrs.get("rating"), "territory": attrs.get("territory"), "owned_app_only": True},
                ))
        return documents[: self.policy.max_items]
