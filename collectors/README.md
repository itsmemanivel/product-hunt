# Cloud source collectors

Collectors are intentionally ordinary Python workers. They do not need an LLM.

The recommended implementation is **Python + deterministic adapters + LangGraph
for the later analysis workflow**. LangChain is a library of model/tool
primitives; LangGraph is the stateful workflow runtime already used by this
repository. Neither should decide whether a source request is permitted. That
decision is enforced by the source adapter, bounded configuration, OAuth
requirements, rate limiting, provenance fields, and retention policy.

Each collector should:

1. Fetch only permitted public/API data.
2. Preserve the direct URL, source, publication date, author metadata, and retrieval timestamp.
3. Write `SourceDocument` JSON records to `runs/<run_id>/raw/<source>.jsonl`.
4. Enqueue a job for the Windows worker.

Recommended source adapters:

- Reddit: official OAuth Data API where permitted.
- GitHub: REST/GraphQL API using a GitHub App or token.
- Product Hunt: official API only with appropriate authorization.
- App/extension/review sites: official API where available; otherwise a compliant crawler with explicit access-gap reporting.

The collector contract is in `src/product_hunt/schemas.py`.

## Available adapters

- `reddit`: OAuth Data API only; no unauthenticated fallback; bounded search.
- `github`: authenticated REST issue search with a descriptive User-Agent.
- `product_hunt`: GraphQL public launch read; token required.
- `apple_store`: App Store Connect reviews for configured owned apps only.
- `chrome_store`: Chrome Web Store reviews for configured owned publisher items only.
- `rss`: public forum RSS/Atom feeds.
- `firecrawl`: targeted Search API queries only.
- `apify`: optional G2/Capterra enrichment actor.

Run locally:

```powershell
$env:PYTHONPATH = "src"
Copy-Item .env.example .env
& .\.venv310\Scripts\python.exe -m collectors.run_all
```

The command writes `data/runs/<run_id>/raw/*.jsonl`, a `manifest.json`, and a
local job for the Windows worker. On the VPS, replace the local artifact store
with the PostgreSQL/object-store adapter described in `cloud/README.md`.

## Policy boundary

The current configuration is explicitly non-commercial. Do not publish or
monetize collected Reddit/Product Hunt data without reviewing and obtaining the
required permissions. Do not use Reddit content to train a model. Keep source
URLs, timestamps, terms URLs, and retrieval metadata with every batch. The
Reddit adapter uses OAuth, a descriptive User-Agent, a bounded query/item
budget, and a request delay; it intentionally does not scrape around API limits.
