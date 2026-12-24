# Reddit Apify Collector

## Overview

The Reddit Apify collector fetches pain-point and willingness-to-pay signals from Reddit using
Apify's official `apify/reddit-scraper` actor. It runs in **comments mode** because real buying
signals ("I'd pay $20/month for this", "been looking for an alternative for years") appear in
comment threads, not post titles.

It uses a **dedicated Apify account** with its own $5/month free credit — completely separate
from the G2/Capterra Apify account — so Reddit scraping never competes with the G2 budget.

---

## Accounts and Tokens

| Purpose | Env var | Apify account |
|---|---|---|
| Reddit scraper | `APIFY_REDDIT_TOKEN` | Dedicated Reddit account |
| G2 / Capterra scraper | `APIFY_TOKEN` | Separate G2 account |

Both accounts are on Apify's free plan ($5/month each). They must be separate because Apify's
free plan is **one-per-customer** — stacking accounts on the same person may breach their ToS
and risk flagging both.

> If `APIFY_REDDIT_TOKEN` is left blank, the collector falls back to `APIFY_TOKEN`. Only do
> this during early testing; leave both set in production.

---

## Cadence and Budget

| Setting | Value | Env var |
|---|---|---|
| Run interval | every **12 hours** | `APIFY_REDDIT_INTERVAL_SECONDS=43200` |
| Cost per run | ~$0.08 (measured) | — |
| Runs per month | ~60 (2/day × 30) | — |
| Monthly cost | **~$4.74** | — |
| Budget used | **~95% of $5** | — |

The Reddit interval is **independent of `COLLECTOR_INTERVAL_SECONDS`**, which controls all
other collectors (GitHub, RSS, Firecrawl, G2, etc.). Changing `COLLECTOR_INTERVAL_SECONDS`
does not affect how often Reddit runs.

### Why 12 hours?

- Measured cost per run: **~$0.079** (65 comments returned across 4 subreddits × 4 queries)
- Full $5 budget ÷ $0.079/run = ~63 runs/month → every ~11.4 hours
- Rounded to **12 hours** for a clean schedule with a small safety margin (~$4.74/month)
- Running every 8 hours would cost ~$7.11/month (over budget)

### Cost variability

The per-run cost is not fixed. The config uses:
- 4 `communityNames` × 4 `communityQueries` = **up to 16 post slots** (maxPostsPerCommunity
  applies per query)
- Up to 6 comments per post

Theoretical maximum: ~$0.37/run (if all 16 slots fill with 6 comments each). In practice,
most queries return fewer matching posts, keeping runs near $0.08. **Watch the Apify dashboard
for the first 3–4 runs** and adjust the interval or `maxPostsPerCommunity` if costs spike.

---

## How the Interval Works

`cloud/collector_loop.py` runs all collectors on the main `COLLECTOR_INTERVAL_SECONDS` tick.
On each tick it checks whether `APIFY_REDDIT_INTERVAL_SECONDS` has elapsed since the last
Reddit run. If not, it builds a config that excludes `apify_reddit` from `enabled_sources`
for that tick. Reddit always runs on the **first tick** after startup (last_reddit_run=0).

```
startup
  │
  ▼
tick (every COLLECTOR_INTERVAL_SECONDS)
  ├─ now - last_reddit_run >= 43200?
  │     YES → include apify_reddit, update last_reddit_run
  │     NO  → exclude apify_reddit this tick
  └─ run all other enabled collectors
```

---

## Configuration

All settings in `.env` (copy from `.env.example`):

```env
# Dedicated Reddit Apify account token
APIFY_REDDIT_TOKEN=apify_api_xxxxxxxxxxxx

# Actor (do not change — this is Apify's official actor)
APIFY_REDDIT_ACTOR_ID=apify~reddit-scraper

# Run interval in seconds (independent of COLLECTOR_INTERVAL_SECONDS)
APIFY_REDDIT_INTERVAL_SECONDS=43200

# Actor input (comments mode, 4 subreddits × 4 queries)
APIFY_REDDIT_INPUT='{ "scrapeMode": "comments", ... }'
```

---

## Actor Input (Default)

```json
{
  "scrapeMode": "comments",
  "communityNames": ["smallbusiness", "Entrepreneur", "SaaS", "freelance"],
  "communityQueries": ["would pay", "too expensive", "manual process", "looking for an alternative"],
  "communitySort": "new",
  "communityTimeFilter": "month",
  "maxPostsPerCommunity": 1,
  "commentSort": "top",
  "maxCommentsPerPost": 6,
  "maxCommentDepth": 2,
  "includeCommentReplies": true,
  "includeCommunityRules": false,
  "includeNsfw": false
}
```

**Key design choices:**
- `scrapeMode: comments` — WTP signals live in replies, not titles
- `communityQueries` search **inside** named subreddits — avoids giant pinned megathreads
  (an 8,000-comment "Promote your business" thread would blow the budget before the
  `isPinned` filter drops it, since Apify bills per comment scraped)
- `maxPostsPerCommunity: 1` per query — cost control; raise only after confirming cost stays
  well under $5/month on a few monitored runs
- `includeCommentReplies: true`, `maxCommentDepth: 2` — catches nested WTP replies

---

## Noise Filtering (in code)

The collector (`collectors/apify_reddit.py`) drops low-signal rows before they reach the
pipeline:

| Filter | What it drops |
|---|---|
| `isPinned: true` | Mod megathreads, subreddit rules, AutoModerator posts |
| `isLocked: true` | Closed threads with no new signal |
| Body < 40 chars (comment rows only) | Bare replies with no context ("Yes boss understood") |

Comment rows carry no post title, so the collector recovers it from the permalink slug
(e.g. `/r/SaaS/comments/abc123/tired_of_manual_invoicing/` → "Tired of manual invoicing").

---

## Setup Checklist

- [ ] Create a dedicated Apify account for Reddit (separate from G2 account)
- [ ] Copy the Personal API token from **Settings → API & Integrations**
- [ ] Set `APIFY_REDDIT_TOKEN=apify_api_...` in `.env`
- [ ] Ensure `apify_reddit` is in `COLLECTOR_SOURCES` in `.env`
- [ ] Leave `APIFY_REDDIT_INTERVAL_SECONDS=43200` unless you adjust the input and re-measure
- [ ] After the first 3–4 runs, verify cost per run in the Apify dashboard is near $0.08
