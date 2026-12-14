"""FitLoop scheduling on a fake lifecycle: the real TrialLifecycle on a scripted backend and a fake preparer.

Each job ends as scripted after a number of polls. SIGINT is raised from inside the lifecycle's own
operations, never by patching FitLoop. Tests check only external state: the database, the Study,
the backend's job log and the reports.
"""

import os
import signal
import subprocess
import sys
import threading
import time
from collections import Counter

import pytest
from test_backends import FakeBackend
from test_lifecycle import FakePreparer

from june_fit import fit_spec, trial_frame
from june_fit.backends import JobState, SubmitError
from june_fit.fit_loop import (
    CircuitBreakerTripped, Detached, FirstTrialFailed, FitLoop, FitSummary, Interrupt, SubmitFailed, interrupt_flag,
)
from june_fit.trial_lifecycle.ledger import TrialLedger
from june_fit.trial_lifecycle.lifecycle import TrialLifecycle
from june_fit.trial_dir import TrialDir
from june_fit.trial_store import TrialStore

SUCCEEDED = (JobState.SUCCEEDED, 1)


class ScriptedBackend(FakeBackend):
    """A FakeBackend whose nth submission ends as jobs[n] = (state, polls); unscripted jobs succeed after one poll.

    running_at_submit logs how many jobs were running, the new one included, at each submission. The nth
    call to submit raises SubmitError if n is in refusals; if refusals[n] is true, Ctrl-C arrives during it.
    """

    def __init__(self, jobs: dict[int, tuple[JobState, int]]):
        super().__init__()
        self.jobs = jobs
        self.refusals: dict[int, bool] = {}
        self.attempts = 0
        self.polls_left: dict[str, int] = {}
        self.ending: dict[str, JobState] = {}
        self.running_at_submit: list[int] = []

    def submit(self, job_files, job_name) -> str:
        self.attempts += 1
        if self.attempts in self.refusals:
            if self.refusals[self.attempts]:
                signal.raise_signal(signal.SIGINT)
            raise SubmitError("sbatch: error: Invalid partition name specified")
        job_id = super().submit(job_files, job_name)
        self.ending[job_id], self.polls_left[job_id] = self.jobs.get(len(self.submissions), SUCCEEDED)
        self.running_at_submit.append(sum(not status.state.finished for status in self.statuses.values()))
        return job_id

    def poll(self, job_id):
        if job_id in self.polls_left and not self.statuses[job_id].state.finished:
            self.polls_left[job_id] -= 1
            if self.polls_left[job_id] <= 0:
                state = self.ending[job_id]
                self.finish(job_id, state, f"scripted {state.value}", 1.0 if state == JobState.SUCCEEDED else None)
        return super().poll(job_id)


class InterruptingLifecycle:
    """The real TrialLifecycle, raising SIGINT just as the on_call-th call of one operation returns.

    "finish" counts only polls that end a Trial.
    """

    def __init__(self, lifecycle: TrialLifecycle, operation: str | None = None, on_call: int = 1):
        self.lifecycle = lifecycle
        self.operation = operation
        self.on_call = on_call
        self.calls = Counter()

    def called(self, operation: str, result):
        self.calls[operation] += 1
        if operation == self.operation and self.calls[operation] == self.on_call:
            signal.raise_signal(signal.SIGINT)
        return result

    def recover(self):
        return self.called("recover", self.lifecycle.recover())

    def start(self):
        return self.called("start", self.lifecycle.start())

    def evaluator_change(self):
        return self.lifecycle.evaluator_change()

    def poll_jobs(self, running):
        return self.lifecycle.poll_jobs(running)

    def poll_trial(self, running, status=None):
        end = self.lifecycle.poll_trial(running, status)
        return end if end is None else self.called("finish", end)


class Fit:
    """One FitLoop run on a scripted backend, with its database and Study left open for checks."""

    def __init__(self, spec, store: TrialStore, jobs, render_fails, interrupt):
        self.spec = spec
        self.store = store
        self.backend = ScriptedBackend(jobs)
        self.render_fails = render_fails
        self.reports: list[str] = []
        self.open(interrupt)

    def open(self, interrupt) -> None:
        self.ledger = TrialLedger.open(self.spec, self.store)
        lifecycle = TrialLifecycle(
            self.spec, self.ledger, self.backend, self.reports.append, FakePreparer(self.render_fails)
        )
        self.lifecycle = InterruptingLifecycle(lifecycle, *interrupt)

    def restart(self, interrupt=()) -> None:
        """The fitter comes back up on the same files and backend."""
        self.store.close()
        self.store = TrialStore(self.spec.paths.trial_root)
        self.open(interrupt)

    def run(self) -> FitSummary:
        return FitLoop(self.spec, self.ledger, self.lifecycle, self.reports.append).run()

    def states(self) -> list[str]:
        return [trial.state for trial in self.ledger.reads.trials()]

    def asked(self) -> int:
        return len(self.ledger.study.study.trials)


@pytest.fixture
def make_fit(fit_dir):
    fits = []

    def make(
        n_trials=5,
        max_concurrent=1,
        circuit_breaker=3,
        max_hours=None,
        poll_interval=0.001,
        jobs=None,
        render_fails=(),
        interrupt=(),
        smoke_run_alone=True,
    ) -> Fit:
        minimiser = {"n_trials": n_trials} | ({"max_hours": max_hours} if max_hours else {})
        fit_dir.edit_fit(
            lambda fit: fit.update(
                minimiser=minimiser,
                execution={"max_concurrent": max_concurrent, "poll_interval": poll_interval, "smoke_run_alone": smoke_run_alone},
                circuit_breaker=circuit_breaker,
            )
        )
        spec = fit_spec.load(fit_dir.fit_path)
        fits.append(Fit(spec, TrialStore(spec.paths.trial_root), jobs or {}, set(render_fails), interrupt))
        return fits[-1]

    yield make
    for fit in fits:
        fit.store.close()


# Budgets and slots


def test_n_trials_complete_and_none_is_submitted_beyond_the_budget(make_fit):
    fit = make_fit(n_trials=5, max_concurrent=3, jobs={2: (JobState.SUCCEEDED, 3), 3: (JobState.SUCCEEDED, 2)})
    assert fit.run() == FitSummary(complete=5, failed=0)
    assert len(fit.backend.submissions) == 5
    assert fit.states() == ["complete"] * 5


def test_trial_1_runs_alone_then_slots_fill_to_max_concurrent(make_fit):
    fit = make_fit(n_trials=6, max_concurrent=3, jobs={1: (JobState.SUCCEEDED, 3)})
    fit.run()
    assert fit.backend.running_at_submit[:2] == [1, 1], "nothing is submitted while Trial 1 runs"
    assert max(fit.backend.running_at_submit) == 3


def test_without_smoke_run_alone_slots_fill_to_max_concurrent_at_once(make_fit):
    fit = make_fit(n_trials=6, max_concurrent=3, smoke_run_alone=False, jobs={1: (JobState.SUCCEEDED, 3)})
    assert fit.run() == FitSummary(complete=6, failed=0)
    assert fit.backend.running_at_submit[:3] == [1, 2, 3], "Trials 2 and 3 are submitted alongside Trial 1"


def test_without_smoke_run_alone_a_failed_first_trial_still_stops_the_fit_and_drains(make_fit):
    fit = make_fit(n_trials=6, max_concurrent=3, smoke_run_alone=False, jobs={1: (JobState.FAILED, 1), 2: (JobState.SUCCEEDED, 3)})
    with pytest.raises(FirstTrialFailed):
        fit.run()
    assert len(fit.backend.submissions) == 3, "nothing is submitted after the first Trial fails"
    assert fit.states()[1:] == ["complete", "complete"], "the Trials running alongside it are drained"


def test_max_hours_stops_submission_and_drains_running_trials(make_fit):
    slow, slower = (JobState.SUCCEEDED, 40), (JobState.SUCCEEDED, 60)
    fit = make_fit(n_trials=20, max_concurrent=3, max_hours=1 / 3600, poll_interval=0.05, jobs={2: slow, 3: slower, 4: slower})
    assert fit.run() == FitSummary(complete=4, failed=0), "a budget stop is not an error"
    assert len(fit.backend.submissions) == 4
    assert any("max_hours reached" in report and "draining 3" in report for report in fit.reports)


# Failures


def test_breaker_trips_after_failures_in_a_row_and_drains_running_trials(make_fit):
    failed = (JobState.FAILED, 1)
    fit = make_fit(n_trials=10, max_concurrent=3, circuit_breaker=2, jobs={2: failed, 3: failed, 4: (JobState.SUCCEEDED, 5)})
    with pytest.raises(CircuitBreakerTripped, match="2 failures in a row"):
        fit.run()
    assert len(fit.backend.submissions) == 4, "nothing is submitted after the trip"
    assert fit.states() == ["complete", "failed", "failed", "complete"], "running Trials are drained, not cancelled"
    assert "stopped submitting; draining 1 running Trial(s)" in fit.reports


def test_breaker_message_names_the_last_failure(make_fit):
    failed = (JobState.FAILED, 1)
    fit = make_fit(circuit_breaker=2, jobs={2: failed, 3: failed})
    with pytest.raises(CircuitBreakerTripped) as tripped:
        fit.run()
    assert f"; stopped submitting. Last: trial 3, {trial_frame.MODEL_FAILURE} failure: " in str(tripped.value)


def test_breaker_counts_only_failures_in_a_row(make_fit):
    failed = (JobState.FAILED, 1)
    fit = make_fit(n_trials=4, circuit_breaker=2, jobs={2: failed, 4: failed, 6: failed})
    assert fit.run() == FitSummary(complete=4, failed=3)


def test_model_failure_of_first_trial_stops_the_fit(make_fit):
    fit = make_fit(jobs={1: (JobState.FAILED, 1)})
    with pytest.raises(FirstTrialFailed, match="setup is broken"):
        fit.run()
    assert len(fit.backend.submissions) == 1


def test_first_trial_failure_after_a_job_points_at_its_logs(make_fit):
    fit = make_fit(jobs={1: (JobState.FAILED, 1)})
    with pytest.raises(FirstTrialFailed) as failed:
        fit.run()
    trial_dir = TrialDir.of(fit.spec, 1)
    assert str(failed.value).endswith(f". See {trial_dir.stderr} and {trial_dir.stdout}")


def test_render_failure_of_first_trial_stops_the_fit(make_fit):
    fit = make_fit(render_fails={1})
    with pytest.raises(FirstTrialFailed) as failed:
        fit.run()
    assert str(failed.value) == (
        "first Trial (initial values) failed, so the setup is broken; stopping. render failed: cannot render trial 1."
    ), "no job ran, so no logs to point at"
    assert fit.backend.submissions == []


def test_infrastructure_failure_of_first_trial_is_retried_not_aborted(make_fit):
    fit = make_fit(n_trials=3, jobs={1: (JobState.INFRA_FAILED, 1)})
    assert fit.run() == FitSummary(complete=3, failed=1)


def test_model_failure_of_retry_of_first_trial_stops_the_fit(make_fit):
    fit = make_fit(jobs={1: (JobState.INFRA_FAILED, 1), 2: (JobState.FAILED, 1)})
    with pytest.raises(FirstTrialFailed):
        fit.run()
    assert len(fit.backend.submissions) == 2


# Refused submissions


def test_refused_submission_stops_submitting_drains_and_leaves_the_trial_rendered(make_fit):
    fit = make_fit(n_trials=5, max_concurrent=3, jobs={2: (JobState.SUCCEEDED, 5)})
    fit.backend.refusals = {3: False}
    with pytest.raises(SubmitFailed, match="Invalid partition name"):
        fit.run()
    assert fit.states() == ["complete", "complete", "rendered"], "Trial 2 drained; Trial 3 neither failed nor retried"
    assert fit.backend.attempts == 3, "nothing is submitted after the refusal"
    assert "stopped submitting; draining 1 running Trial(s)" in fit.reports


def test_ctrl_c_while_sbatch_is_retried_detaches(make_fit):
    fit = make_fit(n_trials=5, max_concurrent=3, jobs={2: (JobState.SUCCEEDED, 1000)})
    fit.backend.refusals = {3: True}
    with pytest.raises(Detached) as detached:
        fit.run()
    assert detached.value.left_running == 1
    assert fit.states() == ["complete", "submitted", "rendered"]


def test_refused_submission_on_resume_still_drains_the_reattached_trials(make_fit):
    fit = make_fit(n_trials=5, max_concurrent=3, jobs={2: (JobState.SUCCEEDED, 20)})
    fit.backend.refusals = {3: True}
    with pytest.raises(Detached):
        fit.run()
    fit.backend.refusals = {4: False}
    fit.restart()
    with pytest.raises(SubmitFailed):
        fit.run()
    assert fit.states() == ["complete", "complete", "rendered"]
    assert fit.backend.attempts == 4


# Ctrl-C


@pytest.mark.parametrize(
    ("interrupt", "expected"),
    [
        (("recover", 1), 0),  # before Trial 1
        (("finish", 1), 1),  # as Trial 1 is finished, with 3 slots about to open
        (("start", 2), 2),  # while filling the 3 slots
    ],
    ids=["recover", "finish", "start"],
)
def test_nothing_is_asked_or_submitted_after_ctrl_c(make_fit, interrupt, expected):
    fit = make_fit(max_concurrent=3, interrupt=interrupt)
    with pytest.raises(Detached):
        fit.run()
    assert fit.asked() == expected, "nothing is asked after Ctrl-C"
    assert len(fit.backend.submissions) == len(fit.states()) == expected, "nothing is submitted after Ctrl-C"


def test_ctrl_c_with_trials_running_detaches_leaving_them_running(make_fit):
    fit = make_fit(max_concurrent=3, jobs={3: (JobState.SUCCEEDED, 1000)}, interrupt=("finish", 2))
    with pytest.raises(Detached) as detached:
        fit.run()
    assert detached.value.left_running == fit.states().count("submitted") > 0


def test_ctrl_c_after_first_trial_failed_reports_the_failure(make_fit):
    fit = make_fit(jobs={1: (JobState.FAILED, 1)}, interrupt=("finish", 1))
    with pytest.raises(FirstTrialFailed):
        fit.run()


# Resume


def test_resume_reports_running_trials_and_pending_retries(make_fit):
    """Ctrl-C in the pass that finishes Trial 2 (Infrastructure failure) and 4; Trial 3 still runs. Then restart."""
    jobs = {2: (JobState.INFRA_FAILED, 1), 3: (JobState.SUCCEEDED, 1000)}
    fit = make_fit(max_concurrent=3, jobs=jobs, interrupt=("finish", 2))
    with pytest.raises(Detached):
        fit.run()
    assert fit.states() == ["complete", "failed", "submitted", "complete"]
    fit.restart(interrupt=("recover", 1))
    with pytest.raises(Detached):
        fit.run()
    assert fit.reports[-1] == "resume: re-attached 1 running Trial(s), 1 retry(ies) pending"


# wait(0) keeps the main thread almost always in Python code inside the wait, where it holds the wait's lock:
# a signal handled there must not need that lock again.
SIGINT_DURING_WAIT = """
import os, random, signal, threading
from june_fit.fit_loop import Interrupt, interrupt_flag
for _ in range(200):
    with interrupt_flag(Interrupt()) as interrupted:
        ctrl_c = threading.Timer(random.uniform(0, 0.003), os.kill, (os.getpid(), signal.SIGINT))
        ctrl_c.start()
        while not interrupted.wait(0):
            pass
        ctrl_c.join()
"""


def test_ctrl_c_always_wakes_the_wait_between_polls():
    """A Ctrl-C landing anywhere in the fitter's wait between polls is noticed; it never deadlocks the fitter."""
    subprocess.run([sys.executable, "-c", SIGINT_DURING_WAIT], check=True, timeout=30)


def test_ctrl_c_cuts_the_wait_between_polls_short_and_later_waits_still_sleep():
    with interrupt_flag(Interrupt()) as interrupted:
        threading.Timer(0.1, os.kill, (os.getpid(), signal.SIGINT)).start()
        started = time.monotonic()
        assert interrupted.wait(10.0)
        assert time.monotonic() - started < 5.0
    with interrupt_flag(Interrupt()) as quiet:
        started = time.monotonic()
        assert not quiet.wait(0.2)
        assert time.monotonic() - started >= 0.2
