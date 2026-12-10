"""A crash at every call the lifecycle makes, then a restart: the fit always resumes cleanly.

Proxies around the store, the minimiser, the backend and the preparer count every call, whatever the
method, and raise a simulated crash on the Nth. N runs over every call of a clean small fit. Each case
crashes, opens a fresh store, ledger and lifecycle on the same files, recovers and finishes the fit.
"""

from collections import Counter

import pytest
from conftest import FitDir
from optuna.trial import TrialState
from fake_slurm import FakeSlurm
from test_backends import FakeBackend
from test_slurm_backend import HeldSlurmBackend
from test_lifecycle import FakePreparer

from june_fit import fit_spec, minimiser
from june_fit.backends import JobState
from june_fit.trial_lifecycle.ledger import TrialLedger
from june_fit.trial_lifecycle.lifecycle import RunningTrial, TrialLifecycle
from june_fit.trial_store import TrialStore

# The small fit: Trial 2's job fails on infrastructure (Trial 3 is its Retry) and Trial 4 fails to render.
INFRASTRUCTURE_FAILS = {2}
RENDER_FAILS = {4}
TARGET_COMPLETE = 3
REAL_MINIMISER = minimiser.Minimiser


class SimulatedCrash(BaseException):
    """The fitter dying mid-call; BaseException so no handler in the code under test catches it."""


class CallCounter:
    """Counts calls through every proxy; raises SimulatedCrash on call number crash_at, once."""

    def __init__(self, crash_at: int | None):
        self.crash_at = crash_at
        self.calls = 0
        self.crashed = False

    def tick(self) -> None:
        self.calls += 1
        if self.calls == self.crash_at:
            self.crashed = True
            raise SimulatedCrash(f"crash at call {self.calls}")


class CrashingProxy:
    """Forwards everything to wrapped; every call, of a method or of wrapped itself, ticks the counter first."""

    def __init__(self, wrapped, counter: CallCounter):
        self.wrapped = wrapped
        self.counter = counter

    def __getattr__(self, name):
        attribute = getattr(self.wrapped, name)
        if not callable(attribute):
            return attribute

        def counted_call(*args, **kwargs):
            self.counter.tick()
            return attribute(*args, **kwargs)

        return counted_call

    def __call__(self, *args, **kwargs):
        self.counter.tick()
        return self.wrapped(*args, **kwargs)


class CrashingFit:
    """One fit's files and backend; boot() models the fitter coming up, with every dependency proxied."""

    def __init__(self, root, counter: CallCounter, monkeypatch, fake_slurm: FakeSlurm | None):
        FitDir(root)
        self.spec = fit_spec.load(root / "fit.yaml")
        self.counter = counter
        self.backend = FakeBackend() if fake_slurm is None else HeldSlurmBackend(fake_slurm, self.spec.paths.trial_root)
        self.store: TrialStore | None = None

        def crashing_minimiser(*args, **kwargs):
            return CrashingProxy(REAL_MINIMISER(*args, **kwargs), counter)

        monkeypatch.setattr(minimiser, "Minimiser", crashing_minimiser)

    def boot(self) -> tuple[TrialLedger, TrialLifecycle]:
        if self.store is not None:
            self.store.close()
        self.store = TrialStore(self.spec.paths.trial_root)
        ledger = TrialLedger.open(self.spec, CrashingProxy(self.store, self.counter))
        preparer = CrashingProxy(FakePreparer(RENDER_FAILS), self.counter)
        lifecycle = TrialLifecycle(
            self.spec, ledger, CrashingProxy(self.backend, self.counter), lambda message: None, preparer
        )
        return ledger, lifecycle

    def run(self) -> None:
        """Recover, then start and settle Trials until the fit has TARGET_COMPLETE complete Trials."""
        ledger, lifecycle = self.boot()
        for running in lifecycle.recover():
            self.settle(lifecycle, running)
        while [trial.state for trial in ledger.reads.trials()].count("complete") < TARGET_COMPLETE:
            started = lifecycle.start()
            if isinstance(started, RunningTrial):
                self.settle(lifecycle, started)

    def settle(self, lifecycle: TrialLifecycle, running: RunningTrial) -> None:
        """End the job, unless it ended before a crash, and poll its Trial to record it."""
        if not self.backend.poll(running.job_id).state.finished:
            job_name = self.backend.submission(running.job_id).job_name
            trial_number = int(job_name.rpartition("-")[2])
            if trial_number in INFRASTRUCTURE_FAILS:
                self.backend.finish(running.job_id, JobState.INFRA_FAILED, "node lost")
            else:
                self.backend.finish(running.job_id, JobState.SUCCEEDED, loss=float(trial_number))
        lifecycle.poll_trial(running)

    def outline(self) -> list[tuple]:
        """Each Trial's number, state, failure class and the number of the Trial it retries."""
        trials = self.store.trials()
        number_of = {trial.id: trial.trial_number for trial in trials}
        return [
            (trial.trial_number, trial.state, trial.failure_class, number_of.get(trial.retry_of)) for trial in trials
        ]


def run_with_crash_at(
    tmp_path, monkeypatch, crash_at: int | None, fake_slurm: FakeSlurm | None
) -> tuple[CrashingFit, CallCounter]:
    counter = CallCounter(crash_at)
    fit = CrashingFit(tmp_path / f"fit-{crash_at}", counter, monkeypatch, fake_slurm)
    try:
        fit.run()
    except SimulatedCrash:
        fit.run()
    fit.store.close()
    fit.store = TrialStore(fit.spec.paths.trial_root)
    return fit, counter


def assert_clean_resume(fit: CrashingFit, clean_outline: list[tuple]) -> None:
    trials = fit.store.trials()
    assert fit.outline() == clean_outline
    # Every job ran exactly once, and every Trial that rendered has its job.
    job_counts = Counter(fit.backend.job_names())
    rendered_jobs = {trial.job_name for trial in trials if trial.trial_number not in RENDER_FAILS}
    assert set(job_counts) == rendered_jobs and set(job_counts.values()) == {1}
    # The database and the Study agree, and nothing is left running in either.
    study_trials = {trial.number: trial for trial in REAL_MINIMISER(fit.spec, fit.spec.name).study.get_trials()}
    recorded = {trial.optuna_trial_number for trial in trials}
    for trial in trials:
        study_trial = study_trials[trial.optuna_trial_number]
        if trial.state == "complete":
            assert study_trial.state == TrialState.COMPLETE and study_trial.value == float(trial.trial_number)
        else:
            assert study_trial.state == TrialState.FAIL
    assert all(study_trials[number].state == TrialState.FAIL for number in study_trials.keys() - recorded)
    # Trial 1 has the initial values.
    assert trials[0].trial_number == 1 and trials[0].params == fit.spec.initial_values()


@pytest.mark.parametrize(
    "backend",
    # Each fake SLURM command starts Python, so the slurm sweep takes about 90 s.
    ["in-memory", pytest.param("slurm", marks=pytest.mark.slow)],
)
def test_fit_resumes_cleanly_after_a_crash_at_every_call(tmp_path, monkeypatch, backend):
    """On slurm every fit shares one fake SLURM, so a lookup by name also sees the other fits' jobs, which differ
    only in fit token."""
    fake_slurm = FakeSlurm.install(tmp_path / "fake_slurm", monkeypatch, hold=True) if backend == "slurm" else None
    clean_fit, clean_counter = run_with_crash_at(tmp_path, monkeypatch, None, fake_slurm)
    clean_outline = clean_fit.outline()
    assert [state for _, state, _, _ in clean_outline] == ["complete", "failed", "complete", "failed", "complete"]
    clean_fit.store.close()
    for crash_at in range(1, clean_counter.calls + 1):
        fit, counter = run_with_crash_at(tmp_path, monkeypatch, crash_at, fake_slurm)
        try:
            assert counter.crashed
            assert_clean_resume(fit, clean_outline)
        except AssertionError as error:
            pytest.fail(f"crash at call {crash_at} of {clean_counter.calls}: {error}")
        finally:
            fit.store.close()
