"""Apify-backed Reddit collector.

Fetches Reddit posts/comments through an Apify actor instead of Reddit's own
API, so it needs no Reddit account or app credentials. The actor and its input
are env-driven (APIFY_REDDIT_ACTOR_ID / APIFY_REDDIT_INPUT) so you can swap
actors without code changes; the output mapping below is deliberately defensive
because every Reddit actor names its fields a little differently.

Comments are where willingness-to-pay actually shows up ("I'd pay $20/mo for
this"), so prefer an actor/input that includes a few comments per post.
"""

from __future__ import annotations

from urllib.parse import unquote, urlsplit

import httpx

from .base import CollectorContext, SourcePolicy, document, first_nonempty, response_json
from .config import CollectorConfig

# A single synchronous Apify run is bounded so a free-tier account cannot burn
# its whole monthly allowance on one stuck run.
_RUN_TIMEOUT_SECONDS = 150

# Comment rows carry no post title, so a bare reply ("Yes boss understood") is
# context-free noise. Drop comment bodies shorter than this; substantive
# willingness-to-pay answers are always longer.
_MIN_COMMENT_CHARS = 40


def _post_title_from_url(url: str | None) -> str | None:
    """Recover a readable post title from a Reddit permalink slug.

    Comment permalinks look like
    ``/r/<sub>/comments/<postId>/<slug>/<commentId>/`` — the slug is the
    deslugified post title, which the comment row itself omits.
    """
    if not url:
        return None
    parts = [p for p in urlsplit(url).path.split("/") if p]
    try:
        idx = parts.index("comments")
    except ValueError:
        return None
    # slug sits two segments after "comments" (postId, then slug)
    if len(parts) <= idx + 2:
        return None
    slug = unquote(parts[idx + 2]).replace("_", " ").strip()
    if not slug:
        return None
    return slug[:1].upper() + slug[1:]


class RedditApifyCollector:
    name = "apify_reddit"
    policy = SourcePolicy(
        source=name,
        terms_url="https://docs.apify.com/api/v2",
        min_interval_seconds=1.0,
        max_items=40,
        retention_hours=48,
    )

    def __init__(self, config: CollectorConfig):
        self.config = config

    def collect(self, ctx: CollectorContext):
        # Prefer a dedicated Reddit token (separate Apify account/credit) and
        # fall back to the shared APIFY_TOKEN when only one account is used.
        token = self.config.apify_reddit_token or self.config.apify_token
        if not token or not self.config.apify_reddit_actor_id:
            ctx.notes.append("apify_reddit skipped: APIFY_REDDIT_TOKEN or APIFY_TOKEN, and APIFY_REDDIT_ACTOR_ID, are required")
            return []
        url = f"https://api.apify.com/v2/acts/{self.config.apify_reddit_actor_id}/run-sync-get-dataset-items"
        response = ctx.client.post(
            url,
            params={"token": token, "format": "json", "timeout": _RUN_TIMEOUT_SECONDS},
            json=self.config.apify_reddit_input,
            timeout=httpx.Timeout(_RUN_TIMEOUT_SECONDS + 30, connect=10.0),
        )
        response.raise_for_status()
        payload = response_json(response, self.name)
        rows = payload if isinstance(payload, list) else payload.get("data", [])
        documents = []
        for row in rows[: self.policy.max_items]:
            if not isinstance(row, dict):
                continue
            # Skip pinned/locked posts: these are mod megathreads, subreddit
            # rules, and announcements (e.g. "Promote your business thread",
            # "Talent Tuesday") — zero customer-pain signal, pure noise.
            if row.get("isPinned") or row.get("isLocked"):
                continue
            link = first_nonempty([row.get("url"), row.get("link"), row.get("postUrl"), row.get("commentUrl")])
            body = first_nonempty([
                row.get("body"), row.get("text"), row.get("selftext"),
                row.get("content"), row.get("comment"), row.get("description"),
            ])
            # Posts carry a title; comment rows don't, so recover the post title
            # from the permalink slug to give the comment its missing context.
            title = row.get("title") or _post_title_from_url(link)
            # A comment row (no native title) whose body is a bare fragment adds
            # no signal — drop it before it costs a cluster slot downstream.
            if not row.get("title") and len((body or "").strip()) < _MIN_COMMENT_CHARS:
                continue
            text = "\n\n".join(filter(None, [title, body]))
            if not link or not text.strip():
                continue
            community = first_nonempty([
                row.get("communityName"), row.get("parsedCommunityName"),
                row.get("subreddit"), row.get("community"),
            ])
            documents.append(document(
                source=self.name,
                url=link,
                title=title,
                author=first_nonempty([row.get("username"), row.get("author"), row.get("authorName")]),
                published_at=first_nonempty([
                    row.get("createdAt"), row.get("createdAtFormatted"),
                    row.get("created"), row.get("date"),
                ]),
                text=text,
                metadata={
                    "provider": "apify",
                    "actor_id": self.config.apify_reddit_actor_id,
                    "kind": row.get("dataType") or row.get("type"),
                    "community": community,
                    "score": row.get("upVotes") or row.get("score") or row.get("ups"),
                    "num_comments": row.get("numberOfComments") or row.get("numComments") or row.get("commentCount"),
                },
            ))
        return documents
