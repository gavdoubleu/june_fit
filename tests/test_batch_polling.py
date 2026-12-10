"""The fit loop and rescore poll all their running jobs in one poll_many call per poll interval."""

import yaml

from june_fit.backends import LocalBackend
from june_fit.cli import main
from test_fit import write_model_fit
from test_rescore import NEW_EVALUATOR_SCRIPT


class PollSpy:
    """Wraps LocalBackend's submit, poll and poll_many to log what is polled, and how.

    running holds the jobs submitted and not yet seen finished. A poll outside poll_many is logged in
    lone_polls; each poll_many call logs its job ids and the jobs running at the time.
    """

    def __init__(self, monkeypatch):
        self.running: set[str] = set()
        self.batches: list[tuple[set[str], set[str]]] = []
        self.lone_polls: list[str] = []
        self.inside_poll_many = False
        submit, poll, poll_many = LocalBackend.submit, LocalBackend.poll, LocalBackend.poll_many

        def spied_submit(backend, job_files, job_name):
            job_id = submit(backend, job_files, job_name)
            self.running.add(job_id)
            return job_id

        def spied_poll(backend, job_id):
            if not self.inside_poll_many:
                self.lone_polls.append(job_id)
            return poll(backend, job_id)

        def spied_poll_many(backend, job_ids):
            job_ids = list(job_ids)
            self.batches.append((set(job_ids), set(self.running)))
            self.inside_poll_many = True
            try:
                statuses = poll_many(backend, job_ids)
            finally:
                self.inside_poll_many = False
            assert set(statuses) == set(job_ids)
            self.running -= {job_id for job_id, status in statuses.items() if status.state.finished}
            return statuses

        monkeypatch.setattr(LocalBackend, "submit", spied_submit)
        monkeypatch.setattr(LocalBackend, "poll", spied_poll)
        monkeypatch.setattr(LocalBackend, "poll_many", spied_poll_many)

    def assert_one_call_per_interval(self) -> None:
        assert self.lone_polls == [], "a job was polled on its own"
        assert self.batches, "nothing was polled"
        for polled, running in self.batches:
            assert polled == running, "a poll_many call did not cover exactly the running jobs"
        assert max(len(polled) for polled, _ in self.batches) > 1, "never more than one job to poll at once"


def write_concurrent_fit(root):
    fit_path = write_model_fit(root, n_trials=4)
    fit = yaml.safe_load(fit_path.read_text())
    fit["execution"]["max_concurrent"] = 3
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


def test_fit_loop_polls_all_running_jobs_in_one_poll_many_call_per_interval(tmp_path, monkeypatch):
    fit_path = write_concurrent_fit(tmp_path)
    spy = PollSpy(monkeypatch)
    assert main(["fit", str(fit_path)]) == 0
    spy.assert_one_call_per_interval()


def test_rescore_polls_all_running_jobs_in_one_poll_many_call_per_interval(tmp_path, monkeypatch):
    fit_path = write_concurrent_fit(tmp_path)
    assert main(["fit", str(fit_path)]) == 0
    (tmp_path / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT)
    spy = PollSpy(monkeypatch)
    assert main(["rescore", str(fit_path)]) == 0
    spy.assert_one_call_per_interval()
