import httpx

from collectors.base import CollectorContext, SourcePolicy
from collectors.config import CollectorConfig
from collectors.github import GitHubCollector
from collectors.rss import RSSCollector


def config(**overrides):
    values = dict(
        run_id="test-run",
        data_dir="data",
        user_agent="test-agent",
        enabled_sources=[],
    )
    values.update(overrides)
    return CollectorConfig(**values)


def test_github_adapter_normalizes_issue_and_preserves_provenance():
    def handler(request: httpx.Request):
        assert request.url.path == "/search/issues"
        return httpx.Response(200, json={"items": [{
            "id": 1,
            "number": 4,
            "title": "Manual workflow",
            "body": "This takes hours every week.",
            "html_url": "https://github.com/acme/project/issues/4",
            "created_at": "2026-12-19T00:00:00Z",
            "user": {"login": "author"},
            "labels": [],
        }]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    collector = GitHubCollector(config(github_token="token", github_queries=["manual"]))
    ctx = CollectorContext("test-run", collector.policy, client)
    docs = collector.collect(ctx)
    assert len(docs) == 1
    assert docs[0].source_url == "https://github.com/acme/project/issues/4"
    assert docs[0].metadata["id"] == 1


def test_atom_feed_supports_link_href():
    atom = b'''<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Forum post</title><link href="https://example.com/post"/><summary>Repeated manual work</summary><updated>2026-12-19T00:00:00Z</updated></entry></feed>'''

    def handler(request: httpx.Request):
        return httpx.Response(200, content=atom)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    collector = RSSCollector(config(rss_urls=["https://example.com/feed.xml"]))
    ctx = CollectorContext("test-run", collector.policy, client)
    docs = collector.collect(ctx)
    assert docs[0].source_url == "https://example.com/post"
