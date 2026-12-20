"""Reddit Data API collector.

This adapter uses OAuth, a descriptive User-Agent, bounded searches, and no
unauthenticated fallback.  It collects posts first; comment expansion should be
added only for selected posts to stay within source limits.
"""

from __future__ import annotations

import base64
from typing import Any

from .base import CollectorContext, CollectorError, RateLimitedClient, SourcePolicy, document, response_json
from .config import CollectorConfig


class RedditCollector:
    name = "reddit"
    policy = SourcePolicy(
        source=name,
        terms_url="https://redditinc.com/policies/data-api-terms",
        min_interval_seconds=0.7,
        retention_hours=48,
    )

    def __init__(self, config: CollectorConfig):
        self.config = config

    def collect(self, ctx: CollectorContext):
        if not (self.config.reddit_client_id and self.config.reddit_client_secret and self.config.reddit_username):
            ctx.notes.append("reddit skipped: REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, and REDDIT_USERNAME are required")
            return []
        headers = {
            "User-Agent": ctx_user_agent(ctx, self.config.reddit_username),
        }
        basic = base64.b64encode(f"{self.config.reddit_client_id}:{self.config.reddit_client_secret}".encode()).decode()
        token_response = ctx.client.post(
            "https://www.reddit.com/api/v1/access_token",
            headers={**headers, "Authorization": f"Basic {basic}"},
            data={"grant_type": "client_credentials"},
        )
        token_response.raise_for_status()
        token = response_json(token_response, self.name).get("access_token")
        if not token:
            raise CollectorError("reddit: OAuth response did not contain access_token")
        api = RateLimitedClient(ctx.client, self.policy.min_interval_seconds)
        documents = []
        for subreddit in self.config.reddit_subreddits:
            for query in self.config.reddit_queries:
                if len(documents) >= self.policy.max_items:
                    return documents
                response = api.request(
                    "GET",
                    "https://oauth.reddit.com/search",
                    headers={**headers, "Authorization": f"Bearer {token}"},
                    params={"q": query, "restrict_sr": "on", "sr": subreddit, "sort": "new", "t": "month", "limit": 25, "raw_json": 1},
                )
                payload = response_json(response, self.name)
                for child in payload.get("data", {}).get("children", []):
                    data: dict[str, Any] = child.get("data", {})
                    permalink = data.get("permalink")
                    if not permalink:
                        continue
                    url = f"https://www.reddit.com{permalink}"
                    text = "\n\n".join(filter(None, [data.get("title"), data.get("selftext")]))
                    if not text:
                        continue
                    documents.append(document(
                        source=self.name,
                        url=url,
                        title=data.get("title"),
                        author=data.get("author"),
                        published_at=data.get("created_utc"),
                        text=text,
                        metadata={"id": data.get("id"), "fullname": data.get("name"), "subreddit": data.get("subreddit"), "score": data.get("score"), "num_comments": data.get("num_comments"), "query": query},
                    ))
        return documents


def ctx_user_agent(ctx: CollectorContext, username: str) -> str:
    return f"product-hunt-research:{ctx.run_id}:v0.1 (by /u/{username})"
