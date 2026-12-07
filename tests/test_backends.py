"""LocalBackend runs job.sh scripts and reports normalised states."""

import json
import time
from pathlib import Path

import pytest

from june_fit.backends import JobState, LocalBackend


def wait_until_finished(backend, job_id, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not (status := backend.poll(job_id)).state.finished:
        assert time.monotonic() < deadline, "job did not finish"
        time.sleep(0.01)
    return status


def write_job(job_dir, run_exit, evaluate_exit):
    job_dir.mkdir()
    script = job_dir / "job.sh"
    script.write_text(
        f"echo running\nprintf '{{\"run\": {run_exit}, \"evaluate\": {evaluate_exit}}}' > exit_codes.json\n"
    )
    return script


def test_successful_job_reports_succeeded_and_logs(tmp_path):
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(write_job(tmp_path / "job", 0, 0), "jf-toy-1")
    assert wait_until_finished(backend, job_id).state is JobState.SUCCEEDED
    assert (tmp_path / "job" / "job.out").read_text() == "running\n"


def test_failed_run_reports_failed_with_reason(tmp_path):
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(write_job(tmp_path / "job", 3, "null"), "jf-toy-1")
    status = wait_until_finished(backend, job_id)
    assert status.state is JobState.FAILED and "run command exited 3" in status.reason


def test_job_killed_before_writing_exit_codes_is_failed(tmp_path):
    (tmp_path / "job").mkdir()
    script = tmp_path / "job" / "job.sh"
    script.write_text("kill -9 $$\n")
    backend = LocalBackend(tmp_path / "state")
    status = wait_until_finished(backend, backend.submit(script, "jf-toy-1"))
    assert status.state is JobState.FAILED and "without writing exit codes" in status.reason


def test_fresh_backend_finds_job_by_name_and_reads_its_state(tmp_path):
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(write_job(tmp_path / "job", 0, 0), "jf-toy-1")
    wait_until_finished(backend, job_id)
    restarted = LocalBackend(tmp_path / "state")
    assert restarted.find_by_name("jf-toy-1") == job_id
    assert restarted.poll(job_id).state is JobState.SUCCEEDED
    assert restarted.find_by_name("jf-toy-2") is None


def test_running_job_is_running_until_cancelled(tmp_path):
    (tmp_path / "job").mkdir()
    script = tmp_path / "job" / "job.sh"
    script.write_text("sleep 30\n")
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(script, "jf-toy-1")
    assert backend.poll(job_id).state is JobState.RUNNING
    backend.cancel(job_id)
    assert wait_until_finished(backend, job_id).state is JobState.CANCELLED


def test_restarted_backend_sees_exited_but_unreaped_job_as_finished(tmp_path):
    """A fresh backend (no child handle) recovers the state from exit_codes.json, even before the
    exited job is reaped."""
    first_backend = LocalBackend(tmp_path / "state")
    job_id = first_backend.submit(write_job(tmp_path / "job", 0, 0), "jf-toy-1")
    deadline = time.monotonic() + 10
    while not (tmp_path / "job" / "exit_codes.json").exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)
    time.sleep(0.1)  # the job has exited; first_backend never polls, so it stays a zombie
    restarted_backend = LocalBackend(tmp_path / "state")
    assert restarted_backend.find_by_name("jf-toy-1") == job_id
    assert restarted_backend.poll(job_id).state is JobState.SUCCEEDED
    first_backend.children[job_id].wait()


def test_corrupt_registry_files_do_not_break_poll_or_cancel(tmp_path):
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(write_job(tmp_path / "job", 0, 0), "jf-toy-1")
    wait_until_finished(backend, job_id)
    (backend.registry / "jf-toy-2.json").write_text("")
    (backend.registry / "jf-toy-3.json").write_text('{"job_id": "12')
    restarted = LocalBackend(tmp_path / "state")
    assert restarted.poll(job_id).state is JobState.SUCCEEDED
    assert restarted.poll("999999:1").state is JobState.UNKNOWN
    restarted.cancel("999999:1")
    assert restarted.find_by_name("jf-toy-2") is None


def test_crash_while_writing_registry_leaves_no_unreadable_record(tmp_path, monkeypatch):
    """The fitter dies part-way through rewriting a record: the record on disk stays readable."""
    (tmp_path / "job").mkdir()
    script = tmp_path / "job" / "job.sh"
    script.write_text("sleep 30\n")
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(script, "jf-toy-1")
    real_write_text = Path.write_text

    def write_half_then_die(path, data, *arguments, **keywords):
        real_write_text(path, data[: len(data) // 2])
        raise OSError("killed mid-write")

    monkeypatch.setattr(Path, "write_text", write_half_then_die)
    with pytest.raises(OSError):
        backend.cancel(job_id)
    monkeypatch.undo()
    for record_path in backend.registry.glob("*.json"):
        json.loads(record_path.read_text())
    assert LocalBackend(tmp_path / "state").find_by_name("jf-toy-1") == job_id
    backend.cancel(job_id)
    assert wait_until_finished(backend, job_id).state is JobState.CANCELLED
