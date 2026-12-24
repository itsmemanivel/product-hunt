"""Environment-backed collector configuration."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def csv_env(name: str, default: str = "") -> list[str]:
    return [part.strip().strip('"').strip("'") for part in os.getenv(name, default).split(",") if part.strip()]


def json_env(name: str, default: dict | list | None = None):
    raw = os.getenv(name)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name} must contain valid JSON") from exc


# Free-tier-friendly default input for Apify's official Reddit scraper
# (apify~reddit-scraper, pay-per-event). Comments mode is used deliberately:
# willingness-to-pay shows up in replies ("I pay $40/mo for X and it's
# garbage"), not post titles. communityQueries runs each search term INSIDE the
# named subreddits, which keeps us on real pain posts and off the pinned
# mega-threads (an 8k-comment "Promote your business" thread would be both noise
# and a cost blow-up with comments on). NOTE: maxPostsPerCommunity is applied
# per query, so this is up to 4 queries x 4 communities = 16 post slots.
# A measured comments run with these settings cost ~$0.08 (~$2.40/month daily);
# watch the first few runs' meters since per-query yield varies. Override with
# APIFY_REDDIT_INPUT to match whatever you actually tested.
_DEFAULT_REDDIT_INPUT = {
    "scrapeMode": "comments",
    "communityNames": ["smallbusiness", "Entrepreneur", "SaaS", "freelance"],
    "communityQueries": ["would pay", "too expensive", "manual process", "looking for an alternative"],
    "communitySort": "new",
    "communityTimeFilter": "month",
    "maxPostsPerCommunity": 1,
    "commentSort": "top",
    "maxCommentsPerPost": 6,
    "maxCommentDepth": 2,
    "includeCommentReplies": True,
    "includeCommunityRules": False,
    "includeNsfw": False,
}


@dataclass(frozen=True)
class CollectorConfig:
    run_id: str
    data_dir: str
    user_agent: str
    enabled_sources: list[str] = field(default_factory=list)
    reddit_client_id: str | None = None
    reddit_client_secret: str | None = None
    reddit_username: str | None = None
    reddit_subreddits: list[str] = field(default_factory=list)
    reddit_queries: list[str] = field(default_factory=list)
    github_token: str | None = None
    github_queries: list[str] = field(default_factory=list)
    product_hunt_token: str | None = None
    product_hunt_api_key: str | None = None
    product_hunt_api_secret: str | None = None
    product_hunt_query: str | None = None
    apple_jwt: str | None = None
    apple_app_ids: list[str] = field(default_factory=list)
    chrome_token: str | None = None
    chrome_publisher_id: str | None = None
    chrome_item_ids: list[str] = field(default_factory=list)
    rss_urls: list[str] = field(default_factory=list)
    firecrawl_api_key: str | None = None
    firecrawl_queries: list[str] = field(default_factory=list)
    apify_token: str | None = None
    apify_actor_id: str | None = None
    apify_input: dict = field(default_factory=dict)
    apify_g2_capterra_token: str | None = None
    apify_g2_actor_id: str | None = None
    apify_g2_input: dict = field(default_factory=dict)
    apify_capterra_actor_id: str | None = None
    apify_capterra_input: dict = field(default_factory=dict)
    apify_rotation_enabled: bool = False
    apify_rotation_timezone: str = "Asia/Kolkata"
    apify_reddit_token: str | None = None
    apify_reddit_actor_id: str | None = None
    apify_reddit_input: dict = field(default_factory=dict)
    apify_reddit_interval_seconds: int = 43200
    apify_review_interval_seconds: int = 86400
    firecrawl_limit: int = 5
    firecrawl_scrape: bool = False

    @classmethod
    def from_env(cls) -> "CollectorConfig":
        return cls(
            run_id=os.getenv("PRODUCT_HUNT_RUN_ID") or datetime.now(timezone.utc).strftime("%Y-%m-%d-%H%M%S"),
            data_dir=os.getenv("PRODUCT_HUNT_DATA_DIR", "data"),
            user_agent=os.getenv(
                "COLLECTOR_USER_AGENT",
                "product-hunt-research/0.1 (experimental non-commercial research)",
            ),
            enabled_sources=csv_env("COLLECTOR_SOURCES", "github,product_hunt,rss,firecrawl,apify"),
            reddit_client_id=os.getenv("REDDIT_CLIENT_ID"),
            reddit_client_secret=os.getenv("REDDIT_CLIENT_SECRET"),
            reddit_username=os.getenv("REDDIT_USERNAME"),
            reddit_subreddits=csv_env("REDDIT_SUBREDDITS", "SaaS,startups,smallbusiness,Entrepreneur,webdev,programming,sysadmin,marketing,freelance,indiehackers"),
            reddit_queries=csv_env("REDDIT_QUERIES", '"looking for an alternative","manual process","takes me hours","feature request","would pay"'),
            github_token=os.getenv("GITHUB_TOKEN"),
            github_queries=csv_env("GITHUB_QUERIES", '"feature request" in:title,workaround in:body,manual in:title'),
            product_hunt_token=os.getenv("PRODUCT_HUNT_TOKEN"),
            product_hunt_api_key=os.getenv("PRODUCT_HUNT_API_KEY"),
            product_hunt_api_secret=os.getenv("PRODUCT_HUNT_API_SECRET"),
            product_hunt_query=os.getenv("PRODUCT_HUNT_GRAPHQL_QUERY"),
            apple_jwt=os.getenv("APPLE_APPSTORE_CONNECT_JWT"),
            apple_app_ids=csv_env("APPLE_APP_IDS"),
            chrome_token=os.getenv("CHROME_WEBSTORE_TOKEN"),
            chrome_publisher_id=os.getenv("CHROME_PUBLISHER_ID"),
            chrome_item_ids=csv_env("CHROME_ITEM_IDS"),
            rss_urls=csv_env("PUBLIC_FORUM_RSS_URLS"),
            firecrawl_api_key=os.getenv("FIRECRAWL_API_KEY"),
            firecrawl_queries=csv_env("FIRECRAWL_QUERIES", '"manual process" software,"looking for an alternative" SaaS'),
            apify_token=os.getenv("APIFY_TOKEN"),
            apify_actor_id=os.getenv("APIFY_ACTOR_ID", "ricardo_dev~g2-capterra-saas-finder"),
            apify_input=json_env("APIFY_INPUT", {}) or {},
            apify_g2_capterra_token=os.getenv("APIFY_G2_CAPTERRA_TOKEN") or os.getenv("APIFY_TOKEN"),
            apify_g2_actor_id=os.getenv("APIFY_G2_ACTOR_ID"),
            apify_g2_input=json_env("APIFY_G2_INPUT", {}) or {},
            apify_capterra_actor_id=os.getenv("APIFY_CAPTERRA_ACTOR_ID"),
            apify_capterra_input=json_env("APIFY_CAPTERRA_INPUT", {}) or {},
            apify_rotation_enabled=os.getenv("APIFY_ROTATION_ENABLED", "false").strip().lower() == "true",
            apify_rotation_timezone=os.getenv("APIFY_ROTATION_TIMEZONE", "Asia/Kolkata"),
            apify_reddit_token=os.getenv("APIFY_REDDIT_TOKEN"),
            apify_reddit_actor_id=os.getenv("APIFY_REDDIT_ACTOR_ID", "apify~reddit-scraper"),
            apify_reddit_input=json_env("APIFY_REDDIT_INPUT", _DEFAULT_REDDIT_INPUT) or _DEFAULT_REDDIT_INPUT,
            apify_reddit_interval_seconds=max(60, int(os.getenv("APIFY_REDDIT_INTERVAL_SECONDS", "43200"))),
            apify_review_interval_seconds=max(60, int(os.getenv("APIFY_REVIEW_INTERVAL_SECONDS", "86400"))),
            firecrawl_limit=max(1, int(os.getenv("FIRECRAWL_LIMIT", "5"))),
            firecrawl_scrape=os.getenv("FIRECRAWL_SCRAPE", "false").strip().lower() == "true",
        )
