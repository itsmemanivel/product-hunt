import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from cloud import codex_runner
from product_hunt import codex_analysis, codex_worker, jobs
from product_hunt.comparison import compare, render_comparison
from product_hunt.schemas import ResearchBatch, RejectionReview
from product_hunt.storage import Claim
from worker import windows_worker


def batch(n=2):
    return ResearchBatch(run_id="sample", documents=[
        {"source": "rss", "source_url": f"https://example.com/{i}?signature=SECRET",
         "text": f"Manual invoices cost hours {i}. fake-credential", "author": "hidden-author",
         "metadata": {"session": "hidden-field"}} for i in range(n)])


def fake_cli(request):
    assert "fake-credential" not in str(request)
    assert "hidden-" not in str(request) and "SECRET" not in str(request)
    schema = request["schema"]
    assert schema["additionalProperties"] is False
    content = json.loads(request["prompt"].splitlines()[-1])
    if schema["title"] == "Extraction":
        data = {"findings": [
            dict(document_id=row["document_id"], cluster="manual-invoices", problem="Manual invoices",
                 customer="bookkeepers", quote="Manual invoices", workaround=None, payment_evidence=None)
            for row in content]}
    elif schema["title"] == "Shortlist":
        data = {"candidates": [dict(cluster="manual-invoices", problem="Manual invoices",
                                    customer="bookkeepers", workaround=None, gap=None, risk=None,
                                    next_action="check evidence", mvp_days=4,
                                    supporting_observation_ids=["d0"],
                                    score=dict(demand=15, frequency=10, severity=10, payment=20, gap=10,
                                               reach=15, feasibility=10, recurring=5, interests=5))]}
    else:
        assert "score" not in content["candidate"]
        data = {"reviews": [dict(cluster="manual-invoices",
                                 **{key: "pass" for key in RejectionReview.model_fields})]}
    return {"data": data, "tokens": 100}


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://example.invalid/test")
    monkeypatch.setenv("DB_PASSWORD", "fake-credential")
    monkeypatch.setenv("CODEX_BATCH_SIZE", "25")
    monkeypatch.setattr(codex_analysis, "invoke", Mock(side_effect=fake_cli))
    monkeypatch.setattr(jobs.httpx, "post", Mock())
    monkeypatch.setattr(windows_worker, "PROJECT_ROOT", tmp_path)


def test_codex_checkpoint_and_comparison(tmp_path):
    output = codex_analysis.analyze(batch(26), tmp_path)
    assert output.tokens == 400 and len(output.data["opportunities"]) == 1
    assert codex_analysis.analyze(batch(26), tmp_path).data == output.data
    assert codex_analysis.invoke.call_count == 4
    reports = {engine: dict(output.data, engine=engine) for engine in ("ollama", "codex")}
    result = compare("sample", reports)
    assert result["matches"][0]["decision"] == "agreement"
    assert "100/100" in render_comparison(result)
    reports["ollama"]["opportunities"] = []
    assert compare("sample", reports)["matches"][0]["decision"] == "disagreement"
    reports["ollama"]["candidates"] = []
    assert len(compare("sample", reports)["codex_only"]) == 1
    with pytest.raises(ValueError):
        compare("wrong-run", reports)


def test_comparison_accepts_empty_published_lists(tmp_path):
    reports = {
        engine: {"run_id": "empty", "engine": engine, "observations": [],
                 "candidates": [], "opportunities": [], "errors": []}
        for engine in ("ollama", "codex")
    }
    result = compare("empty", reports)
    assert result["matches"] == []
    assert "Matches (0)" in render_comparison(result)


def test_benchmark_reads_only_and_caps_documents(tmp_path, monkeypatch):
    objects = Mock()
    objects.download_file.side_effect = lambda key, path: path.write_text(batch(30).model_dump_json())
    monkeypatch.setattr(codex_worker, "ObjectStorage", lambda: objects)
    monkeypatch.setattr(codex_worker, "CloudJobStore", Mock(side_effect=AssertionError))
    codex_worker.run_once(tmp_path, "sample")
    assert codex_analysis.invoke.call_count == 3
    assert "d25" not in codex_analysis.invoke.call_args_list[0].args[0]["prompt"]
    objects.upload_file.assert_not_called()
    jobs.httpx.post.assert_not_called()


def test_unverified_quote_is_not_cached(tmp_path):
    codex_analysis.invoke.side_effect = None
    codex_analysis.invoke.return_value = {"data": {"findings": [
        dict(document_id="d0", cluster="x", problem="p", customer="c", quote="invented",
             workaround=None, payment_evidence=None)]}, "tokens": 1}
    result = codex_analysis.analyze(batch(), tmp_path)
    assert result.data["opportunities"] == []
    assert list(tmp_path.rglob("*.json"))


def test_upload_retry_reuses_report_and_lost_lease_cannot_publish(tmp_path):
    queue, objects = Mock(), Mock()
    objects.upload_file.side_effect = [True, False, True, True]
    queue.claim_notification.return_value = None
    compute = Mock(return_value=jobs.Result({"run_id": "sample", "opportunities": []}, "mock"))
    def run(n):
        return jobs.execute(Claim("job", "sample", "codex", n, {}), queue, objects, tmp_path, compute)
    assert not run(1)
    assert queue.finish.call_args.kwargs["retry_seconds"] == 300
    assert run(2)
    compute.assert_called_once()
    queue.renew.return_value = False
    assert not run(3)
    assert objects.upload_file.call_count == 4
    assert queue.finish.call_count == 2


@pytest.mark.parametrize("engine", ["ollama", "codex", "comparison"])
def test_discord_retries_separately(tmp_path, engine):
    queue, objects = Mock(), Mock()
    queue.claim_notification.return_value = ("job", "sample", engine, "report", "md", 1)
    objects.presigned_url.side_effect = lambda key, ttl: "https://example.invalid/" + key
    jobs.httpx.post.side_effect = OSError("disconnected")
    jobs.deliver(queue, objects)
    queue.notification_result.assert_called_once_with("job", 1, False)
    jobs.httpx.post.side_effect = None
    jobs.deliver(queue, objects)
    queue.notification_result.assert_called_with("job", 1, True)
    assert jobs.DISCORD_TITLES[engine] in jobs.httpx.post.call_args.kwargs["json"]["content"]
    queue.finish.assert_not_called()


def test_codex_cli_no_inherited_environment_and_parses_usage(monkeypatch):
    monkeypatch.setattr(codex_runner.shutil, "which", lambda *args, **kwargs: "/bin/codex")
    events = [{"type": "item.completed", "item": {"type": "agent_message", "text": '{"findings":[]}'}},
              {"type": "turn.completed", "usage": {"input_tokens": 12, "output_tokens": 4}}]
    cli = Mock(side_effect=[Mock(returncode=0, stdout="", stderr="Logged in using ChatGPT"),
                            Mock(returncode=0, stdout="\n".join(map(json.dumps, events)))])
    monkeypatch.setattr(codex_runner.subprocess, "run", cli)
    result = codex_runner.invoke({"schema": {}, "prompt": "data", "model": "test-model"})
    assert result == {"data": {"findings": []}, "tokens": 16}
    args, kwargs = cli.call_args
    assert "read-only" in args[0] and "--output-schema" in args[0]
    assert kwargs["input"] == "data"
    assert set(kwargs["env"]) == {"HOME", "PATH", "LANG", "CODEX_HOME"}


def test_comparison_claim_on_windows_does_not_require_ollama(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKER_ONCE", "true")
    monkeypatch.setenv("PRODUCT_HUNT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DB_CONNECTION_STRING", "test")
    store = Mock()
    store.claim_notification.return_value = None
    objects = Mock()
    keys = {e: f"runs/sample/{e}/attempt-1/report.json" for e in ("ollama", "codex")}
    claim = Claim("compare", "sample", "comparison", 1, {"reports": keys, "run_id": "sample"})
    store.claim_next.return_value = claim
    objects.download_file.side_effect = lambda key, path: path.write_text(json.dumps(
        dict(run_id="sample", engine=key.split("/")[2], opportunities=[])))
    monkeypatch.setattr(windows_worker, "ObjectStorage", lambda: objects)
    monkeypatch.setattr(windows_worker, "CloudJobStore", lambda: store)
    monkeypatch.setattr(windows_worker, "ensure_ollama", Mock(side_effect=AssertionError))
    monkeypatch.setattr(windows_worker, "WorkerProgress", Mock())
    windows_worker.main()
    windows_worker.ensure_ollama.assert_not_called()
    assert store.claim_next.call_args.args[1] == ("comparison",)
    assert objects.upload_file.call_count == 2
    assert store.finish.call_args.kwargs["report"].endswith("comparison/attempt-1/report.json")
