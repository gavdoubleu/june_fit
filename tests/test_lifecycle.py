"""TrialLifecycle on a FakeBackend, a fake preparer and a real ledger.

Tests check only external state: the database, the Study and the fake backend's job log.
"""

import dataclasses
import time

import pytest
from optuna.trial import TrialState
from test_backends import FakeBackend

from june_fit import fit_spec, renderer, trial_frame
from june_fit.backends import JobState
from june_fit.trial_dir import TrialDir
from june_fit.trial_frame import INFRASTRUCTURE_FAILURE, MODEL_FAILURE, RESOURCE_LIMIT_FAILURE, PreparedTrial
from june_fit.trial_lifecycle.ledger import TrialLedger
from june_fit.trial_lifecycle.lifecycle import RunningTrial, TrialEnd, TrialLifecycle
from june_fit.trial_store import TrialStore


class FakePreparer:
    """Writes a bare trial dir and job script; raises a RenderError for the trial numbers in render_fails."""

    def __init__(self, render_fails: set[int]):
        self.render_fails = render_fails

    def __call__(self, spec, trial_number, values, seed, evaluator, job_name) -> PreparedTrial:
        if trial_number in self.render_fails:
            raise renderer.RenderError(f"cannot render trial {trial_number}")
        trial_dir = TrialDir.of(spec, trial_number)
        trial_dir.path.mkdir(parents=True)
        trial_dir.job_script.write_text("true\n")
        return PreparedTrial(trial_dir, job_name, "config", "v1")


class Fitter:
    """One fit's files, backend and preparer; restart() models the fitter coming back up."""

    def __init__(self, spec):
        self.spec = spec
        self.backend = FakeBackend()
        self.render_fails: set[int] = set()
        self.reports: list[str] = []
        self.store: TrialStore | None = None
        self.restart()

    def restart(self) -> None:
        if self.store is not None:
            self.store.close()
        self.store = TrialStore(self.spec.paths.trial_root)
        self.ledger = TrialLedger.open(self.spec, self.store)
        self.lifecycle = TrialLifecycle(
            self.spec, self.ledger, self.backend, self.reports.append, FakePreparer(self.render_fails)
        )

    def start(self) -> RunningTrial:
        running = self.lifecycle.start()
        assert isinstance(running, RunningTrial)
        return running

    def end(self, running: RunningTrial, state: JobState, reason: str = "", loss: float | None = None) -> TrialEnd:
        """The job ends in state; the lifecycle polls and records it."""
        self.backend.finish(running.job_id, state, reason, loss)
        return self.lifecycle.poll_trial(running)

    def trial(self, trial_number: int):
        return next(trial for trial in self.ledger.reads.trials() if trial.trial_number == trial_number)

    def study_state(self, trial_number: int) -> TrialState:
        return self.ledger.study.study.trials[self.trial(trial_number).optuna_trial_number].state


@pytest.fixture
def make_fitter(fit_dir):
    fitters = []

    def make(**fit_changes) -> Fitter:
        fit_dir.edit_fit(lambda fit: fit.update(fit_changes))
        fitters.append(Fitter(fit_spec.load(fit_dir.fit_path)))
        return fitters[-1]

    yield make
    for fitter in fitters:
        fitter.store.close()


@pytest.fixture
def fitter(make_fitter):
    return make_fitter()


# Classification of each JobState


@pytest.mark.parametrize(
    ("state", "loss", "failure_class"),
    [
        (JobState.SUCCEEDED, 2.5, None),
        (JobState.SUCCEEDED, None, MODEL_FAILURE),
        (JobState.FAILED, None, MODEL_FAILURE),
        (JobState.RESOURCE_LIMIT, None, RESOURCE_LIMIT_FAILURE),
        (JobState.INFRA_FAILED, None, INFRASTRUCTURE_FAILURE),
        (JobState.CANCELLED, None, INFRASTRUCTURE_FAILURE),
        (JobState.UNKNOWN, 2.5, None),
        (JobState.UNKNOWN, None, INFRASTRUCTURE_FAILURE),
    ],
)
def test_each_job_state_is_recorded_in_database_and_study(fitter, state, loss, failure_class):
    end = fitter.end(fitter.start(), state, "reason", loss)
    trial = fitter.trial(1)
    assert end.failure_class == trial.failure_class == failure_class
    if failure_class is None:
        assert trial.state == "complete"
        assert fitter.store.told_loss(trial.id) == loss
        assert fitter.study_state(1) == TrialState.COMPLETE
    else:
        assert trial.state == "failed"
        assert fitter.study_state(1) == TrialState.FAIL


# Retries


def test_infrastructure_failure_is_retried_up_to_max_retries(make_fitter):
    fitter = make_fitter(max_retries=2)
    for _ in range(3):
        fitter.end(fitter.start(), JobState.INFRA_FAILED, "node lost")
    fitter.start()
    first, second, third, fresh = (fitter.trial(number) for number in (1, 2, 3, 4))
    assert [second.retry_of, third.retry_of, fresh.retry_of] == [first.id, second.id, None]
    assert first.params == second.params == third.params
    token = fitter.store.fit_token().token
    assert fitter.backend.job_names() == [trial_frame.job_name(fitter.spec, token, number) for number in (1, 2, 3, 4)]


@pytest.mark.parametrize("seed_policy", ["fixed", "per_trial"])
def test_each_trial_gets_its_policys_seed_and_a_retry_its_originals(make_fitter, seed_policy):
    fitter = make_fitter(seed_policy=seed_policy)
    fitter.end(fitter.start(), JobState.INFRA_FAILED, "node lost")
    fitter.start()
    fitter.store.close()
    fitter.restart()
    fitter.start()
    original, retry, fresh = (fitter.trial(number) for number in (1, 2, 3))
    assert retry.retry_of == original.id
    assert original.seed == retry.seed == fitter.spec.trial_seed(1)
    assert fresh.seed == fitter.spec.trial_seed(3)


def test_resource_limit_is_retried_once_then_recorded_as_model(fitter):
    fitter.end(fitter.start(), JobState.RESOURCE_LIMIT, "wall time")
    end = fitter.end(fitter.start(), JobState.RESOURCE_LIMIT, "wall time")
    fitter.start()
    first, retry, fresh = (fitter.trial(number) for number in (1, 2, 3))
    assert first.failure_class == RESOURCE_LIMIT_FAILURE
    assert retry.retry_of == first.id and retry.params == first.params
    assert end.failure_class == retry.failure_class == MODEL_FAILURE
    assert retry.failure_reason.startswith("hit a resource limit again")
    assert fresh.retry_of is None


def test_model_failure_is_never_retried(fitter):
    fitter.end(fitter.start(), JobState.FAILED, "run command exited 1")
    fitter.start()
    assert fitter.trial(2).retry_of is None


def test_render_failure_is_a_model_failure_with_no_job(fitter):
    fitter.render_fails.add(1)
    end = fitter.lifecycle.start()
    trial = fitter.trial(1)
    assert isinstance(end, TrialEnd) and end.failure_class == MODEL_FAILURE and end.is_first_trial
    assert (end.trial_number, end.log_files) == (1, ()), "no job, so no logs"
    assert trial.state == "failed" and trial.failure_reason.startswith("render failed")
    assert fitter.study_state(1) == TrialState.FAIL
    assert fitter.backend.job_names() == []
    fitter.start()
    assert fitter.trial(2).retry_of is None


def test_fresh_lifecycle_works_out_pending_retries_oldest_failure_first(fitter):
    first, second = fitter.start(), fitter.start()
    fitter.end(second, JobState.INFRA_FAILED, "node lost")
    time.sleep(0.01)  # ended_at has millisecond resolution
    fitter.end(first, JobState.INFRA_FAILED, "node lost")
    fitter.restart()
    fitter.start()
    fitter.start()
    fitter.start()
    assert [fitter.trial(number).retry_of for number in (3, 4, 5)] == [second.trial_id, first.trial_id, None]


# First-Trial flag


def test_first_trial_flag_marks_trial_one_and_its_retries_only(fitter):
    first_end = fitter.end(fitter.start(), JobState.INFRA_FAILED, "node lost")
    retry_end = fitter.end(fitter.start(), JobState.SUCCEEDED, loss=1.0)
    later_end = fitter.end(fitter.start(), JobState.SUCCEEDED, loss=1.0)
    assert [first_end.is_first_trial, retry_end.is_first_trial, later_end.is_first_trial] == [True, True, False]
    assert fitter.trial(1).params == fitter.spec.initial_values()


def test_end_of_a_job_names_its_trial_and_log_files(fitter):
    fitter.end(fitter.start(), JobState.SUCCEEDED, loss=1.0)
    end = fitter.end(fitter.start(), JobState.FAILED, "exit 1")
    trial_dir = TrialDir.of(fitter.spec, 2)
    assert (end.trial_number, end.log_files) == (2, (trial_dir.stderr, trial_dir.stdout))


# Jobs across a restart


def test_job_finished_while_fitter_down_is_collected_not_resubmitted(fitter):
    running = fitter.start()
    fitter.backend.finish(running.job_id, JobState.SUCCEEDED, loss=3.0)
    fitter.restart()
    [recovered] = fitter.lifecycle.recover()
    fitter.lifecycle.poll_trial(recovered)
    assert fitter.trial(1).state == "complete"
    assert fitter.study_state(1) == TrialState.COMPLETE
    assert len(fitter.backend.submissions) == 1


@pytest.mark.parametrize(("loss", "state"), [(4.0, "complete"), (None, "failed")])
def test_job_the_backend_forgot_is_decided_by_its_result_file(fitter, loss, state):
    running = fitter.start()
    fitter.backend.finish(running.job_id, JobState.SUCCEEDED, loss=loss)
    fitter.backend = FakeBackend()
    fitter.restart()
    [recovered] = fitter.lifecycle.recover()
    fitter.lifecycle.poll_trial(recovered)
    trial = fitter.trial(1)
    assert trial.state == state
    if loss is None:
        assert trial.failure_class == INFRASTRUCTURE_FAILURE
    assert fitter.backend.submissions == []


# A database written before Timeout failure was renamed Resource-limit failure


def store_legacy_timeout(fitter, trial_number: int) -> None:
    fitter.store.connection.execute(
        "UPDATE trials SET failure_class = 'timeout' WHERE trial_number = ?", (trial_number,)
    )
    fitter.store.connection.commit()


def test_stored_timeout_failure_is_retried_on_resume(fitter):
    fitter.end(fitter.start(), JobState.FAILED, "stand-in")
    store_legacy_timeout(fitter, 1)
    fitter.restart()
    fitter.start()
    assert fitter.trial(1).failure_class == RESOURCE_LIMIT_FAILURE
    assert fitter.trial(2).retry_of == fitter.trial(1).id


def test_resource_limit_after_a_stored_timeout_is_recorded_as_model(fitter):
    fitter.end(fitter.start(), JobState.FAILED, "stand-in")
    store_legacy_timeout(fitter, 1)
    fitter.restart()
    end = fitter.end(fitter.start(), JobState.RESOURCE_LIMIT, "wall time")
    assert end.failure_class == fitter.trial(2).failure_class == MODEL_FAILURE


# A database written before fit tokens


def test_trial_in_flight_in_a_database_from_before_tokens_is_adopted_by_its_stored_name(fitter):
    old_name = f"jf-{fitter.spec.name}-1"
    running = fitter.start()
    fitter.store.connection.execute(
        "UPDATE trials SET job_name = ?, state = 'rendered', job_id = NULL, submitted_at = NULL", (old_name,)
    )
    fitter.store.connection.execute("DROP TABLE fit")
    fitter.backend.submissions[0] = dataclasses.replace(fitter.backend.submissions[0], job_name=old_name)
    fitter.restart()
    [recovered] = fitter.lifecycle.recover()
    assert recovered.job_id == running.job_id
    assert fitter.trial(1).job_name == old_name
    fitter.end(recovered, JobState.SUCCEEDED, loss=1.0)
    fitter.start()
    token = fitter.store.fit_token().token
    assert fitter.backend.job_names() == [old_name, f"jf-{fitter.spec.name}-{token}-2"]
