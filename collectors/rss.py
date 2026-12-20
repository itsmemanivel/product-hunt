"""Small RSS/Atom collector for public forums and community feeds."""

from __future__ import annotations

from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

import httpx

from .base import CollectorContext, RateLimitedClient, SourcePolicy, document
from .config import CollectorConfig


class RSSCollector:
    name = "public_forums"
    policy = SourcePolicy(source=name, terms_url="https://www.rssboard.org/rss-specification", min_interval_seconds=1.0, retention_hours=720)

    def __init__(self, config: CollectorConfig):
        self.config = config

    def collect(self, ctx: CollectorContext):
        client = RateLimitedClient(ctx.client, self.policy.min_interval_seconds)
        documents = []
        seen_urls: set[str] = set()
        for feed_url in self.config.rss_urls:
            try:
                response = client.request("GET", feed_url, headers={"User-Agent": ctx.policy.source})
            except httpx.HTTPError as exc:
                ctx.notes.append(f"rss feed unavailable: {feed_url} ({type(exc).__name__})")
                continue
            try:
                root = ElementTree.fromstring(response.content)
            except ElementTree.ParseError as exc:
                ctx.notes.append(f"rss skipped malformed feed: {feed_url} ({exc})")
                continue
            items = list(root.findall(".//item")) + list(root.findall(".//{http://www.w3.org/2005/Atom}entry"))
            for item in items:
                def value(*names):
                    for name in names:
                        node = item.find(name)
                        if node is None:
                            node = item.find(f"{{http://www.w3.org/2005/Atom}}{name}")
                        if node is not None and node.text:
                            return node.text.strip()
                    return None
                link_node = item.find("link")
                if link_node is None:
                    link_node = item.find("{http://www.w3.org/2005/Atom}link[@rel='alternate']")
                if link_node is None:
                    link_node = item.find("{http://www.w3.org/2005/Atom}link")
                url = (link_node.get("href") if link_node is not None else None) or value("link")
                title = value("title")
                summary = value("description", "summary", "content")
                if not url or not summary or url in seen_urls:
                    continue
                seen_urls.add(url)
                published = value("pubDate", "published", "updated")
                try:
                    published = parsedate_to_datetime(published).isoformat() if published and "," in published else published
                except (TypeError, ValueError):
                    pass
                documents.append(document(source=self.name, url=url, title=title, text="\n\n".join(filter(None, [title, summary])), published_at=published, metadata={"feed_url": feed_url}))
                if len(documents) >= self.policy.max_items:
                    return documents
        return documents
