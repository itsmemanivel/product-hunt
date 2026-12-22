import json
import threading
from unittest.mock import Mock, call

import pytest

from worker import progress, windows_worker


@pytest.fixture(autouse=True)
def isolated_worker(tmp_path, monkeypatch):
    monkeypatch.setenv("PRODUCT_HUNT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(windows_worker, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(windows_worker, "notify_discord", Mock())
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
        return tmp_path / "run.json"

    monkeypatch.setattr(windows_worker, "run_batch", batch)
    cloud, local = Mock(), Mock()
    log = windows_worker.process_job(
        "job", {"run_id": "run", "input_path": "input.json"}, cloud_job, Mock(), cloud, local
    )
    (cloud if cloud_job else local).complete.assert_called_once_with("job")
    assert "completed job:" in log.read_text()
    assert "PermissionError" in log.read_text()
    if broken != "init":
        tracker.close.assert_called_once_with()


def test_failed_job_keeps_original_error_and_next_job_runs(tmp_path, monkeypatch):
    queue = Mock()
    queue.claim_next.side_effect = [
        ("first", {"run_id": "one", "input_path": "one.json"}),
        ("second", {"run_id": "two", "input_path": "two.json"}),
        None,
    ]
    monkeypatch.setenv("DB_CONNECTION_STRING", "test")
    monkeypatch.setenv("WORKER_ONCE", "false")
    monkeypatch.setattr(windows_worker, "CloudJobStore", lambda: queue)
    monkeypatch.setattr(windows_worker, "ObjectStorage", Mock())
    monkeypatch.setattr(windows_worker, "ensure_ollama", Mock())
    monkeypatch.setattr(windows_worker, "run_batch", Mock(side_effect=[ValueError("bad input"), tmp_path / "two.json"]))
    tracker = Mock()
    tracker.close.side_effect = RuntimeError("dashboard unavailable")
    monkeypatch.setattr(windows_worker, "WorkerProgress", Mock(return_value=tracker))
    monkeypatch.setattr(windows_worker, "time", Mock())
    windows_worker.time.sleep.side_effect = [None, None, StopIteration]
    with pytest.raises(StopIteration):
        windows_worker.main()
    assert queue.complete.call_args_list == [
        call("first", "failed", "ValueError: bad input"), call("second")
    ]
    assert tracker.close.call_count == 2
    assert json.loads((tmp_path / "worker_status.json").read_text())["status"] == "waiting"
