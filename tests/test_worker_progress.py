import json
import threading
from unittest.mock import ANY, Mock, call

import pytest
from product_hunt.storage import Claim

from worker import progress, windows_worker


@pytest.fixture(autouse=True)
def isolated_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("PRODUCT_HUNT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(windows_worker, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.setattr(progress, "_system_metrics", lambda: {"cpu_percent": 12})


@pytest.mark.parametrize("final_stage, percent", [("complete", 100), ("failed", 0)])
def test_close_resets_job_to_waiting(tmp_path, final_stage, percent):
    tracker = progress.WorkerProgress("run", tmp_path)
    try:
        tracker.update("extract", 1, 2, "Extracting")
        assert json.loads(tracker.path.read_text())["percent"] == 35
        tracker.update(final_stage, 1, 1, "Done")
        assert json.loads(tracker.path.read_text())["percent"] == percent
    finally:
        tracker.close()
    status = json.loads(tracker.path.read_text())
    assert status["stage"] == status["status"] == "waiting"
    assert status["percent"] == 0
    assert status["eta_seconds"] is None
    assert status.get("cpu_percent") is None
    assert not tracker._telemetry_thread.is_alive()


def test_delayed_metrics_cannot_overwrite_waiting(tmp_path, monkeypatch):
    sampling = threading.Event()
    release = threading.Event()

    def slow_metrics():
        sampling.set()
        release.wait(5)
        return {"cpu_percent": 42}

    monkeypatch.setattr(progress, "_system_metrics", slow_metrics)
    tracker = progress.WorkerProgress("run", tmp_path)
    sample = threading.Thread(target=tracker._write_snapshot)
    sample.start()
    try:
        assert sampling.wait(2)
        tracker.close()
    finally:
        release.set()
        sample.join(2)
    assert not sample.is_alive()
    assert json.loads(tracker.path.read_text())["status"] == "waiting"


@pytest.mark.parametrize("cloud_job", [True, False])
@pytest.mark.parametrize("broken", ["init", "update", "close"])
def test_dashboard_errors_do_not_fail_a_job(tmp_path, monkeypatch, cloud_job, broken):
    tracker = Mock()
    error = PermissionError("status file locked")
    if broken != "init":
        getattr(tracker, broken).side_effect = error
    factory = Mock(return_value=tracker, side_effect=error if broken == "init" else None)
    monkeypatch.setattr(windows_worker, "WorkerProgress", factory)

    def batch(input_path, output_path, callback):
        callback("extract", 1, 1, "Extracted")
        output = tmp_path / "run.json"
        output.write_text('{"run_id":"run","opportunities":[]}')
        return output

    monkeypatch.setattr(windows_worker, "run_batch", batch)
    cloud, local = Mock(), Mock(root=tmp_path)
    payload = {"run_id": "run", "input_path": "input.json", "input_object": "runs/run/input.json"}
    claim = Claim("job", "run", "ollama", 1, payload) if cloud_job else None
    objects = Mock()
    objects.download_file.side_effect = lambda key, path: path.write_text('{"run_id":"run"}')
    log = windows_worker.process_job(
        "job", payload, claim, objects, cloud, local
    )
    if cloud_job:
        cloud.finish.assert_called_once_with(claim, report="runs/run/ollama/attempt-1/report.json",
                                             markdown="runs/run/ollama/attempt-1/report.md", model=ANY, tokens=None)
    else:
        local.complete.assert_called_once_with("job")
    assert "completed job:" in log.read_text()
    assert "PermissionError" in log.read_text()
    if broken != "init":
        tracker.close.assert_called_once_with()


def test_failed_job_keeps_original_error_and_next_job_runs(tmp_path, monkeypatch):
    queue = Mock()
    first = Claim("first", "one", "ollama", 1, {"run_id": "one", "input_object": "runs/one/input.json"})
    second = Claim("second", "two", "ollama", 1, {"run_id": "two", "input_object": "runs/two/input.json"})
    queue.claim_next.side_effect = [None, first, second, None]
    monkeypatch.setenv("DB_CONNECTION_STRING", "test")
    monkeypatch.setenv("WORKER_ONCE", "false")
    monkeypatch.setattr(windows_worker, "CloudJobStore", lambda: queue)
    objects = Mock()
    objects.download_file.side_effect = lambda key, path: path.write_text(json.dumps({"run_id": key.split("/")[1]}))
    monkeypatch.setattr(windows_worker, "ObjectStorage", lambda: objects)
    (tmp_path / "two.json").write_text('{"run_id":"two","opportunities":[]}')
    monkeypatch.setattr(windows_worker, "ensure_ollama", Mock())
    monkeypatch.setattr(windows_worker, "run_batch", Mock(side_effect=[ValueError("bad input"), tmp_path / "two.json"]))
    tracker = Mock()
    tracker.close.side_effect = RuntimeError("dashboard unavailable")
    monkeypatch.setattr(windows_worker, "WorkerProgress", Mock(return_value=tracker))
    monkeypatch.setattr(windows_worker, "time", Mock())
    windows_worker.time.sleep.side_effect = StopIteration
    with pytest.raises(StopIteration):
        windows_worker.main()
    assert queue.finish.call_args_list == [
        call(first, error="ValueError", retry_seconds=0),
        call(second, report=ANY, markdown=ANY, model=ANY, tokens=None)
    ]
    assert tracker.close.call_count == 2
    assert json.loads((tmp_path / "worker_status.json").read_text())["status"] == "waiting"
