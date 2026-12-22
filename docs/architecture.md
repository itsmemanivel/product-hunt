# Dual-engine research: one collection, three reports

[Deployment and benchmark](deployment.md) · [Windows worker](worker.md) · [Collector operations](docker.md) · [Queue diagnostics](postgres.sql)

The collector stores one input in private Cloudflare R2. Supabase tracks work, not document bodies. Codex on DigitalOcean and Ollama on Windows independently review the same collection. Only Windows compares their results. The PC can sleep without blocking the Codex report.

## Flowchart

```mermaid
flowchart TB
    subgraph DO["DigitalOcean · 1 vCPU / 1 GB"]
        C["Docker collector · every 6 h"]
        T["systemd timer · 5 min after exit"]
        B["Python broker · one claim"]
        X["Codex CLI · separate Linux user"]
        T --> B
        B -->|"Clean excerpts via stdin"| X
        X -->|"Validated structured results"| B
    end
    X <-->|"ChatGPT login · remote inference"| API["OpenAI"]
    C -->|"1. Store input and manifest"| R[("Private R2")]
    C -->|"2. Atomic enqueue"| Q[("Supabase jobs and leases")]
    Q -->|"codex"| B
    R -->|"Shared input"| B
    subgraph PC["Windows PC · startup, sign-in, resume"]
        W["Queue poller"]
        O["Ollama + LangGraph"]
        M["Deterministic comparison · no model"]
        W -->|"ollama"| O
        W -->|"comparison"| M
    end
    Q -->|"Windows jobs only"| W
    R -->|"Shared input"| O
    R -->|"Both committed JSON reports"| M
    B --> P["Publish on producing host"]
    O --> P
    M --> P
    P -->|"3. Upload JSON and Markdown"| R
    P -->|"4. Commit keys + queue notification"| Q
    Q -->|"Both engine jobs complete"| J["Create one comparison job"]
    J --> Q
    Q -->|"5. Immediate attempt; retry separately"| D["Discord webhook"]
    D --> A["ChatGPT / Codex"]
    D --> L["Ollama"]
    D --> S["Consolidated"]
```

The publish box represents [shared code](../src/product_hunt/jobs.py), not another service. Each producer attempts its notification immediately after both uploads and the database commit. **Neither individual report waits for its sibling.** Either host can retry a pending notification using the same webhook.

## Queue contract

- [Schema and migration](../cloud/schema.sql), [queue transactions](../src/product_hunt/storage.py). One row per `(run_id, engine)` for research/comparison jobs. Single-engine mode is the default. Dual mode creates `research:<run_id>:ollama` and `research:<run_id>:codex` in one transaction. Old `research:<run_id>` rows default to Ollama; no automatic backfill or resend. Use a fresh run ID for every collection.
- Workers claim eligible rows with `FOR UPDATE SKIP LOCKED`. The attempt counter fences expired workers. A five-minute lease renews every minute during processing. An interrupted job becomes claimable after expiry by its own engine. A pre-migration running row without a lease needs manual inspection.
- Successful completion records model, duration of this attempt, token count when reported, and both object keys. A lock on the parent run serializes sibling completion. Whichever engine finishes second queues `comparison:<run_id>` with both **committed** JSON keys. The Windows poller gives comparison priority and can process it even with Ollama offline.
- The parent starts pending, remains running while any job is outstanding, then becomes completed if all succeeded or failed if any failed. A failed engine does not invalidate its sibling. No comparison until both succeed. If the PC sleeps after Ollama finishes, comparison waits for its next poll.
- Notification state is independent: `pending → sent`. A two-minute reservation protects concurrent senders; a failed POST is deferred five minutes. Each poll also checks one outstanding message. Delivery is at least once: a crash between webhook acceptance and database acknowledgement can duplicate a message. With no webhook configured, delivery stays pending.
- The collector’s local SQLite fallback remains Ollama-only. The cloud path requires both Supabase and R2. MCP, an inbound HTTP endpoint, and paid API fallback are not required.

## Data, scoring and comparison

| Operation | Contract |
|---|---|
| Collection | `runs/<run>/input.json`, `manifest.json` and `raw/<source>.jsonl`. Results are never read by the other research engine. |
| Ollama | [LangGraph](../src/product_hunt/graph.py) extracts, groups, scores and reviews locally. Observation IDs retain document identity. The Windows report also remains under `data/reports/`. |
| Codex | [Broker](../src/product_hunt/codex_worker.py) fetches input. [Analysis](../src/product_hunt/codex_analysis.py) skips blank/duplicate texts and uses excerpts up to 4,000 characters. Extraction batches are bounded by count and UTF-8 bytes, not an exact token estimate. Only temporary IDs and scrubbed excerpts go to the runner, not credentials, raw metadata or signed URLs. |
| Evidence | Check extraction quotes against excerpts and IDs against input. Score findings in bounded groups, shortlist up to six distinct candidate slugs, then run fresh reviews without optimistic scores, using up to 12 supporting records each. Checkpoints are keyed by model, prompt, evidence and schema. |
| Publication | Both models use the nine [score fields](../src/product_hunt/schemas.py) totaling 100. Publish at most three scoring at least 80 with all seven rejection gates passing. Zero survivors is valid. JSON retains reviewed candidates, observations and coverage details, including non-shortlisted items. |
| Comparison | [Local Python](../src/product_hunt/comparison.py) matches normalized slugs first, otherwise requires a common source URL and problem-word Jaccard similarity ≥ 0.5. One-to-one matches prefer more shared sources. A shortlist difference or ≥20-point score gap is a disagreement. Other pairs are agreements or both held. Unmatched candidates are listed separately. These are heuristics, not market validation. |
| Output | `runs/<run>/<ollama\|codex\|comparison>/attempt-<n>/report.json` and `report.md`. Read the keys in Supabase; a stale attempt may have uploaded unreferenced objects. Older report paths remain untouched. |
| Discord | Separate labeled messages with signed links, default seven days. Expiration affects access links, not the underlying private objects. Keep the channel private. |

## Recovery and resources

- A validated local JSON report is cached before uploading. Publication failures retry after five minutes through attempt 3. Retrying on the same machine reuses that cache. A lost database acknowledgement is resolved via the committed state or lease expiry. Keep caches until the corresponding job is safely published.
- Recognized Codex quota errors defer the job and create a one-hour local cooldown. No automatic API billing fallback. Check account credit settings and remaining allowance; a Plus subscription is not unlimited. Other processing errors are logged for manual retry. See [SQL diagnostics](postgres.sql).
- The timer launches at most one broker; it exits after one job or an empty poll. The [Compose overlay](../cloud/dual.compose.yml) shares an advisory lock with the broker. Collection waits if a Codex job is active; the broker skips a tick if collection is active. Collection sleeps six hours **after** a run, so start times can drift. Comparison never consumes Droplet RAM.
- The synthetic CLI test peaked at 223 MiB for one small request, not the whole process group. The broker checks available RAM first. Its unit applies 320 MiB soft and 400 MiB hard limits and a two-hour timeout. Inspect actual cgroup peak and journal before increasing volume.
- R2 storage and local caches grow over time. Do not expire input while either analysis is pending, or engine reports while comparison or delivery is pending. No automatic deletion is installed.
