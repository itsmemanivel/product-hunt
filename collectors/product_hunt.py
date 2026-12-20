"""Product Hunt GraphQL collector for public launch data."""

from __future__ import annotations

from .base import CollectorContext, CollectorError, SourcePolicy, document, response_json
from .config import CollectorConfig


DEFAULT_QUERY = """
query LatestPosts($first: Int!) {
  posts(first: $first) {
    edges { node { id name tagline description url createdAt } }
  }
}
""".strip()


class ProductHuntCollector:
    name = "product_hunt"
    policy = SourcePolicy(source=name, terms_url="https://api.producthunt.com/v2/docs", min_interval_seconds=1.0, retention_hours=720)

    def __init__(self, config: CollectorConfig):
        self.config = config

    def collect(self, ctx: CollectorContext):
        token = self.config.product_hunt_token
        if not token and self.config.product_hunt_api_key and self.config.product_hunt_api_secret:
            token_response = ctx.client.post(
                "https://api.producthunt.com/v2/oauth/token",
                headers={
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                    "User-Agent": ctx.policy.source,
                },
                json={
                    "client_id": self.config.product_hunt_api_key,
                    "client_secret": self.config.product_hunt_api_secret,
                    "grant_type": "client_credentials",
                },
            )
            token_response.raise_for_status()
            token = response_json(token_response, self.name).get("access_token")
        if not token:
            ctx.notes.append("product_hunt skipped: PRODUCT_HUNT_TOKEN or PRODUCT_HUNT_API_KEY and PRODUCT_HUNT_API_SECRET are required")
            return []
        query = self.config.product_hunt_query or DEFAULT_QUERY
        response = ctx.client.post(
            "https://api.producthunt.com/v2/api/graphql",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": ctx.policy.source},
            json={"query": query, "variables": {"first": min(self.policy.max_items, 50)}},
        )
        response.raise_for_status()
        payload = response_json(response, self.name)
        if payload.get("errors"):
            raise CollectorError(f"product_hunt: GraphQL errors: {payload['errors']}")
        edges = payload.get("data", {}).get("posts", {}).get("edges", [])
        documents = []
        for edge in edges:
            item = edge.get("node", {})
            url = item.get("url")
            text = "\n\n".join(filter(None, [item.get("name"), item.get("tagline"), item.get("description")]))
            if url and text:
                documents.append(document(source=self.name, url=url, title=item.get("name"), text=text, published_at=item.get("createdAt"), metadata={"id": item.get("id")}))
        return documents
