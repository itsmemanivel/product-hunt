"""Integration checks against a disposable local cluster only, never the configured cloud DSN."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest

from product_hunt.storage import CloudJobStore


@pytest.fixture()
def queue(monkeypatch):
    port = os.getenv("TEST_PG_PORT")
    if not port:
        pytest.skip("Set TEST_PG_PORT for isolated local PostgreSQL tests")
    import psycopg

    name = "test_" + uuid4().hex
    local = f"host=127.0.0.1 port={int(port)} user=testworker dbname=postgres"
    ddl = (Path(__file__).parents[1] / "cloud/schema.sql").read_text()
    with psycopg.connect(local, autocommit=True) as admin:
        admin.execute(f"CREATE SCHEMA {name}")
        try:
            monkeypatch.setenv("DB_CONNECTION_STRING", local + f" options=-csearch_path={name}")
            store = CloudJobStore()
            with store._connect() as con:
                con.execute(ddl.split("-- Additive migration")[0])
                con.execute("INSERT INTO research_runs(run_id) VALUES ('legacy')")
                con.execute("INSERT INTO jobs(job_id,run_id,kind,payload) VALUES ('old','legacy','research','{}')")
                con.execute(ddl)
                con.execute(ddl)
            yield store
        finally:
            admin.execute(f"DROP SCHEMA {name} CASCADE")


def finish(store, job):
    return store.finish(job, report=job.engine+".json", markdown=job.engine+".md")


def test_legacy_leases_retries_and_notifications(queue):
    assert not queue.claim_next("cloud", ("codex",))
    old = queue.claim_next("windows")
    assert old.engine == "ollama"
    assert queue.renew(old)
    assert not queue.claim_next("other")
    with queue._connect() as con:
        con.execute("UPDATE jobs SET lease_expires_at=now()-interval '1 second'")
    current = queue.claim_next("other")
    assert current.attempt == 2 and not finish(queue, old)
    assert finish(queue, current)
    assert not queue.claim_next("pc", ("comparison",))
    assert queue.claim_notification("old")[-1] == 1
    assert not queue.claim_notification()
    queue.notification_result("old", 1, False)
    assert not queue.claim_notification()
    with queue._connect() as con:
        con.execute("UPDATE jobs SET notify_after=now()")
    assert queue.claim_notification()[-1] == 2
    queue.notification_result("old", 2, True)
    assert not queue.claim_notification()


@pytest.mark.parametrize("first_engine", ["ollama", "codex", "both"])
def test_pair_fan_in(queue, first_engine):
    finish(queue, queue.claim_next("pc"))
    queue.enqueue("research:r", "r", {"run_id": "r"}, dual=True)
    jobs = [queue.claim_next("pc"), queue.claim_next("cloud", ("codex",))]
    assert [job.engine for job in jobs] == ["ollama", "codex"]
    if first_engine == "both":
        with ThreadPoolExecutor(2) as pool:
            assert all(pool.map(lambda job: finish(queue, job), jobs))
    else:
        if first_engine == "codex":
            jobs.reverse()
        assert finish(queue, jobs[0])
        assert not queue.claim_next("pc", ("comparison",))
        with queue._connect() as con:
            assert con.execute("SELECT status,completed_at FROM research_runs WHERE run_id='r'").fetchone() == ("running", None)
        assert finish(queue, jobs[1])
    queue.enqueue("research:r", "r", {"run_id": "r"}, dual=True)
    assert not queue.claim_next("cloud", ("codex",))
    pair = queue.claim_next("pc", ("comparison",))
    assert pair.payload["reports"] == {"codex": "codex.json", "ollama": "ollama.json"}
    assert finish(queue, pair)
    with queue._connect() as con:
        assert con.execute("SELECT status FROM research_runs WHERE run_id='r'").fetchone() == ("completed",)
        assert con.execute("SELECT count(*) FROM jobs WHERE run_id='r' AND notification_status='pending'").fetchone() == (3,)


def test_failure_and_backoff_do_not_enqueue_comparison(queue):
    finish(queue, queue.claim_next("pc"))
    queue.enqueue("research:r", "r", {}, dual=True)
    assert queue.finish(queue.claim_next("pc"), error="ValueError")
    codex = queue.claim_next("cloud", ("codex",))
    assert queue.finish(codex, error="QuotaExceeded", retry_seconds=3600)
    assert not queue.claim_next("cloud", ("codex",))
    with queue._connect() as con:
        con.execute("UPDATE jobs SET available_at=now()")
    assert finish(queue, queue.claim_next("cloud", ("codex",)))
    assert not queue.claim_next("pc", ("comparison",))
    with queue._connect() as con:
        assert con.execute("SELECT status FROM research_runs WHERE run_id='r'").fetchone() == ("failed",)


def test_collect_to_three_notifications(queue, monkeypatch, tmp_path):
    """Real SQL and workers with in-memory R2, synthetic inference and a recording webhook."""
    import json
    from unittest.mock import Mock
    from collectors import run_all
    from product_hunt import jobs, codex_worker, codex_analysis
    from worker import windows_worker

    finish(queue, queue.claim_next("legacy-pc"))
    queue.notification_result("old", 0, True)
    bucket = {}

    class Objects:
        enabled = True

        def upload_file(self, path, key):
            bucket[key] = Path(path).read_bytes()
            return True

        def download_file(self, key, path):
            Path(path).write_bytes(bucket[key])
            return True

        def presigned_url(self, key, ttl):
            assert key in bucket
            return "https://example.invalid/" + key

    monkeypatch.setenv("WORKER_ONCE", "true")
    monkeypatch.setenv("ENABLE_CODEX", "true")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.invalid/hook")
    monkeypatch.setenv("PRODUCT_HUNT_DATA_DIR", str(tmp_path / "pc"))
    webhook = Mock()
    monkeypatch.setattr(jobs.httpx, "post", webhook)
    for module in (run_all, codex_worker, windows_worker):
        monkeypatch.setattr(module, "ObjectStorage", Objects)
    monkeypatch.setattr(windows_worker, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(windows_worker, "WorkerProgress", Mock())
    monkeypatch.setattr(windows_worker, "ensure_ollama", Mock())
    doc = run_all.SourceDocument(source="rss", source_url="https://example.com", text="manual reconciliation")
    source = Mock()
    source.name = "rss"
    source.policy.terms_url = "https://example.com"
    source.collect.return_value = [doc]
    monkeypatch.setattr(run_all, "build_collectors", lambda config: [source])
    run_all.run(run_all.CollectorConfig(run_id="staging", data_dir=str(tmp_path / "collector"),
                                       user_agent="test", enabled_sources=[]))
    monkeypatch.setattr(codex_analysis, "invoke", lambda request: {"data": {"findings": []}, "tokens": 10})
    broker = tmp_path / "broker"
    (broker / "logs").mkdir(parents=True)
    codex_worker.run_once(broker)
    assert webhook.call_count == 1
    output = tmp_path / "ollama.json"
    output.write_text(json.dumps({"run_id": "staging", "opportunities": []}))
    monkeypatch.setattr(windows_worker, "run_batch", Mock(return_value=output))
    windows_worker.main()
    assert webhook.call_count == 2
    windows_worker.main()
    windows_worker.main()
    assert webhook.call_count == 3
    for index, engine in enumerate(("codex", "ollama", "comparison")):
        content = webhook.call_args_list[index].kwargs["json"]["content"]
        assert jobs.DISCORD_TITLES[engine] in content
        for ext in ("json", "md"):
            assert f"runs/staging/{engine}/attempt-1/report.{ext}" in content
    with queue._connect() as con:
        assert con.execute("SELECT count(*) FROM jobs WHERE run_id='staging' "
                           "AND status='completed' AND notification_status='sent'").fetchone() == (3,)
