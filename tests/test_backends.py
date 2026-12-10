"""LocalBackend runs job.sh scripts and reports normalised states; FakeBackend runs nothing."""

import json
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from june_fit.backends import JobFiles, JobState, JobStatus, LocalBackend
from june_fit.trial_dir import TrialDir


@dataclass(frozen=True)
class Submission:
    job_id: str
    job_name: str
    job_files: JobFiles


class FakeBackend:
    """In-memory ExecutionBackend for other test modules: a job runs until finish() is called.

    Every submission is logged. A job this backend never saw polls UNKNOWN, so a fresh FakeBackend
    models a backend that has forgotten its jobs.
    """

    def __init__(self):
        self.submissions: list[Submission] = []
        self.statuses: dict[str, JobStatus] = {}

    def submit(self, job_files: JobFiles, job_name: str) -> str:
        job_id = f"fake-{len(self.submissions) + 1}"
        self.submissions.append(Submission(job_id, job_name, job_files))
        self.statuses[job_id] = JobStatus(JobState.RUNNING)
        return job_id

    def poll(self, job_id: str) -> JobStatus:
        return self.statuses.get(job_id, JobStatus(JobState.UNKNOWN, f"no record of fake job {job_id}"))

    def poll_many(self, job_ids) -> dict[str, JobStatus]:
        return {job_id: self.poll(job_id) for job_id in job_ids}

    def cancel(self, job_id: str) -> None:
        if job_id in self.statuses and not self.statuses[job_id].state.finished:
            self.statuses[job_id] = JobStatus(JobState.CANCELLED, "cancelled by june-fit")

    def find_by_name(self, job_name: str) -> str | None:
        found = [submission.job_id for submission in self.submissions if submission.job_name == job_name]
        return found[-1] if found else None

    def finish(self, job_id: str, state: JobState, reason: str = "", loss: float | None = None) -> None:
        """End a job in state; with a loss, the job first writes a valid result file beside its script."""
        if loss is not None:
            TrialDir(self.submission(job_id).job_files.script.parent).result.write_text(json.dumps({"status": "ok", "loss": loss}))
        self.statuses[job_id] = JobStatus(state, reason)

    def submission(self, job_id: str) -> Submission:
        return next(submission for submission in self.submissions if submission.job_id == job_id)

    def job_names(self) -> list[str]:
        return [submission.job_name for submission in self.submissions]


def wait_until_finished(backend, job_id, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not (status := backend.poll(job_id)).state.finished:
        assert time.monotonic() < deadline, "job did not finish"
        time.sleep(0.01)
    return status


def write_job(job_dir, run_exit, evaluate_exit):
    """A job whose script records the given exit codes where its JobFiles say."""
    job_files = TrialDir(job_dir).job_files()
    return write_script(
        job_dir,
        f"echo running\nprintf '{{\"run\": {run_exit}, \"evaluate\": {evaluate_exit}}}' > {job_files.exit_codes}\n",
    )


def write_script(job_dir, text):
    job_dir.mkdir()
    job_files = TrialDir(job_dir).job_files()
    job_files.script.write_text(text)
    return job_files


def test_successful_job_reports_succeeded_and_logs(tmp_path):
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(write_job(tmp_path / "job", 0, 0), "jf-toy-1")
    assert wait_until_finished(backend, job_id).state is JobState.SUCCEEDED
    assert TrialDir(tmp_path / "job").stdout.read_text() == "running\n"


def test_failed_run_reports_failed_with_reason(tmp_path):
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(write_job(tmp_path / "job", 3, "null"), "jf-toy-1")
    status = wait_until_finished(backend, job_id)
    assert status.state is JobState.FAILED and "run command exited 3" in status.reason


def test_logs_and_exit_codes_go_where_job_files_say_not_beside_the_script(tmp_path):
    """The SLURM case: a scheduler writes logs and reads exit codes at paths away from the script."""
    (tmp_path / "script_dir").mkdir()
    (tmp_path / "elsewhere").mkdir()
    job_files = JobFiles(
        script=tmp_path / "script_dir" / "run.sh",
        stdout=tmp_path / "elsewhere" / "out.log",
        stderr=tmp_path / "elsewhere" / "err.log",
        exit_codes=tmp_path / "elsewhere" / "codes.json",
    )
    job_files.script.write_text(
        f"echo running\necho oops >&2\nprintf '{{\"run\": 0, \"evaluate\": 4}}' > {job_files.exit_codes}\n"
    )
    backend = LocalBackend(tmp_path / "state")
    status = wait_until_finished(backend, backend.submit(job_files, "jf-toy-1"))
    assert status.state is JobState.FAILED and "evaluate command exited 4" in status.reason
    assert (job_files.stdout.read_text(), job_files.stderr.read_text()) == ("running\n", "oops\n")
    assert sorted(path.name for path in (tmp_path / "script_dir").iterdir()) == ["run.sh"]


def test_job_killed_before_writing_exit_codes_is_failed(tmp_path):
    job_files = write_script(tmp_path / "job", "kill -9 $$\n")
    backend = LocalBackend(tmp_path / "state")
    status = wait_until_finished(backend, backend.submit(job_files, "jf-toy-1"))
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
    job_files = write_script(tmp_path / "job", "sleep 30\n")
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(job_files, "jf-toy-1")
    assert backend.poll(job_id).state is JobState.RUNNING
    backend.cancel(job_id)
    assert wait_until_finished(backend, job_id).state is JobState.CANCELLED


def test_restarted_backend_sees_exited_but_unreaped_job_as_finished(tmp_path):
    """A fresh backend (no child handle) recovers the state from exit_codes.json, even before the
    exited job is reaped."""
    first_backend = LocalBackend(tmp_path / "state")
    job_id = first_backend.submit(write_job(tmp_path / "job", 0, 0), "jf-toy-1")
    deadline = time.monotonic() + 10
    while not TrialDir(tmp_path / "job").exit_codes.exists():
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
    job_files = write_script(tmp_path / "job", "sleep 30\n")
    backend = LocalBackend(tmp_path / "state")
    job_id = backend.submit(job_files, "jf-toy-1")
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


# FakeBackend


def test_fake_job_runs_until_finished_and_writes_its_result(tmp_path):
    backend = FakeBackend()
    job_id = backend.submit(TrialDir(tmp_path).job_files(), "jf-toy-1")
    assert backend.poll(job_id).state is JobState.RUNNING
    backend.finish(job_id, JobState.SUCCEEDED, loss=1.5)
    assert backend.poll(job_id).state is JobState.SUCCEEDED
    assert json.loads(TrialDir(tmp_path).result.read_text()) == {"status": "ok", "loss": 1.5}
    assert backend.job_names() == ["jf-toy-1"]
    assert backend.find_by_name("jf-toy-1") == job_id


def test_fresh_fake_backend_has_forgotten_every_job(tmp_path):
    job_id = FakeBackend().submit(TrialDir(tmp_path).job_files(), "jf-toy-1")
    forgetful = FakeBackend()
    assert forgetful.poll(job_id).state is JobState.UNKNOWN
    assert forgetful.find_by_name("jf-toy-1") is None


def test_fake_cancel_ends_a_running_job_only(tmp_path):
    backend = FakeBackend()
    running, finished = backend.submit(TrialDir(tmp_path / "a").job_files(), "a"), backend.submit(TrialDir(tmp_path / "b").job_files(), "b")
    backend.finish(finished, JobState.FAILED, "exit 1")
    backend.cancel(running)
    backend.cancel(finished)
    assert backend.poll(running).state is JobState.CANCELLED
    assert backend.poll(finished).state is JobState.FAILED
