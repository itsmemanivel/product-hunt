# Grafana Cloud telemetry setup

The Droplet does not contact Grafana. Collectors write small events to the
Supabase `telemetry_events` table. The Windows worker forwards unsent events to
Grafana Cloud after each polling cycle.

## 1. Apply the schema

Run [cloud/schema.sql](../cloud/schema.sql) in Supabase SQL Editor.

## 2. Create Grafana credentials

In Grafana Cloud:

1. Open your stack.
2. Open the Loki/Logs details page and copy the **logs push URL**.
3. Create a Cloud Access Policy token with log write permission.
4. Copy the Loki user ID shown for the stack.

Never commit the token.

## 3. Configure Windows

Put these values in the local `.env` file, not `.env.example`:

```env
GRAFANA_LOKI_URL=https://your-loki-host/loki/api/v1/push
GRAFANA_LOKI_USER_ID=your-loki-user-id
GRAFANA_LOKI_TOKEN=your-write-token
```

The worker sends compact JSON events only. Research documents and reports stay
in R2. If Grafana is unavailable, events remain unsent in Supabase and retry on
the next worker cycle.

## 4. Verify

After a collector run, query Supabase:

```sql
SELECT event_id, occurred_at, service, event_type, run_id, source,
       severity, payload, loki_sent_at
FROM telemetry_events
ORDER BY event_id DESC
LIMIT 50;
```

In Grafana Explore, query:

```logql
{service="collector"}
```
