"""Queue tests for the collector-to-worker handoff.

These tests deliberately exercise the telemetry-first ordering used by the
collector: the research run already exists as ``collecting`` when enqueue is
called.
"""

import json

from product_hunt.storage import CloudJobStore


class FakeCursor:
    def __init__(self, run_status):
        self.run_status = run_status
        self.statements = []

    def execute(self, sql, params=()):
        self.statements.append((sql, params))
        return self

    def fetchone(self):
        return (self.run_status,)


class FakeConnection:
    def __init__(self, run_status):
        self.cursor = FakeCursor(run_status)

    def __enter__(self):
        return self.cursor

    def __exit__(self, *args):
        return False


def store_with_connection(monkeypatch, connection):
    monkeypatch.setenv("DB_CONNECTION_STRING", "postgresql://test")
    store = CloudJobStore()
    monkeypatch.setattr(store, "_connect", lambda: connection)
    return store


def job_inserts(connection):
    return [
        (sql, params)
        for sql, params in connection.cursor.statements
        if "INSERT INTO jobs" in sql
    ]


def test_telemetry_first_collecting_run_becomes_pending_and_enqueues_ollama(monkeypatch):
    connection = FakeConnection("pending")
    store = store_with_connection(monkeypatch, connection)

    store.enqueue("research:run-1", "run-1", {"input_object": "runs/run-1/input.json"})

    assert len(job_inserts(connection)) == 1
    _, params = job_inserts(connection)[0]
    assert params[0] == "research:run-1"
    assert params[2] == "ollama"
    assert json.loads(params[3]) == {"input_object": "runs/run-1/input.json"}
    assert any("collecting' THEN 'pending'" in sql for sql, _ in connection.cursor.statements)


def test_telemetry_first_collecting_run_enqueues_both_engines(monkeypatch):
    connection = FakeConnection("pending")
    store = store_with_connection(monkeypatch, connection)

    store.enqueue("research:run-2", "run-2", {"run_id": "run-2"}, dual=True)

    engines = [params[2] for _, params in job_inserts(connection)]
    job_ids = [params[0] for _, params in job_inserts(connection)]
    assert engines == ["ollama", "codex"]
    assert job_ids == ["research:run-2:ollama", "research:run-2:codex"]


def test_enqueue_does_not_reset_running_or_completed_runs(monkeypatch):
    for status in ("running", "completed"):
        connection = FakeConnection(status)
        store = store_with_connection(monkeypatch, connection)

        store.enqueue("research:run-3", "run-3", {}, dual=True)

        assert job_inserts(connection) == []


def test_enqueue_is_idempotent_at_job_insert(monkeypatch):
    connection = FakeConnection("pending")
    store = store_with_connection(monkeypatch, connection)

    store.enqueue("research:run-4", "run-4", {}, dual=True)
    store.enqueue("research:run-4", "run-4", {}, dual=True)

    # The database-level ON CONFLICT guard makes repeated calls safe.
    assert len(job_inserts(connection)) == 4
    assert all("ON CONFLICT (job_id) DO NOTHING" in sql for sql, _ in job_inserts(connection))

