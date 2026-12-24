"""Low-memory Supabase-to-Grafana Cloud Loki shipper."""

from __future__ import annotations

import base64
import json
import os
import time
from typing import Any

import httpx

from .storage import CloudJobStore


def ship_events(store: CloudJobStore, limit: int = 100) -> int:
    url = os.getenv("GRAFANA_LOKI_URL")
    user = os.getenv("GRAFANA_LOKI_USER_ID")
    token = os.getenv("GRAFANA_LOKI_TOKEN")
    if not all((url, user, token)):
        return 0
    events = store.unsent_events(limit)
    if not events:
        return 0
    streams: dict[tuple[str, str], list[list[str]]] = {}
    for event in events:
        labels = (event["service"], event["source"] or "none")
        line = json.dumps({
            "event_id": event["event_id"], "event_type": event["event_type"],
            "run_id": event["run_id"], "job_id": event["job_id"],
            "severity": event["severity"], "payload": event["payload"],
        }, default=str, separators=(",", ":"))
        timestamp = str(int(time.time_ns()))
        streams.setdefault(labels, []).append([timestamp, line])
    body = {"streams": [
        {"stream": {"service": service, "source": source}, "values": values}
        for (service, source), values in streams.items()
    ]}
    auth = base64.b64encode(f"{user}:{token}".encode()).decode()
    with httpx.Client(timeout=15.0) as client:
        response = client.post(url, headers={"Authorization": f"Basic {auth}"}, json=body)
        response.raise_for_status()
    store.mark_events_sent([int(event["event_id"]) for event in events])
    return len(events)
