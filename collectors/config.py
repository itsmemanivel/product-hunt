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
        )
