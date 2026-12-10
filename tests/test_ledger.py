"""TrialLedger: write order and Study repair, on a temporary database and a real Optuna journal."""

import pytest
from optuna.trial import TrialState

from june_fit import fit_spec, minimiser
from june_fit.trial_lifecycle.ledger import ScoreLedger, TrialLedger
from june_fit.trial_store import TrialIdentity, TrialStore, TrialStoreError

VALUES = {"infectiousness_scale": 40.0, "seed_multiplier": 1.0, "ignition_offset": 0}


class StudyWriteCrash(Exception):
    pass


@pytest.fixture
def spec(fit_dir):
    return fit_spec.load(fit_dir.fit_path)


class LedgerOpener:
    """Opens a ledger on the fit's trial root; call again to model a restart, close to stop the fitter."""

    def __init__(self, spec: fit_spec.FitSpec):
        self.spec = spec
        self.store: TrialStore | None = None

    def __call__(self) -> TrialLedger:
        self.close()
        self.store = TrialStore(self.spec.paths.trial_root)
        return TrialLedger.open(self.spec, self.store)

    def close(self) -> None:
        if self.store is not None:
            self.store.close()
            self.store = None


@pytest.fixture
def open_ledger(spec):
    opener = LedgerOpener(spec)
    yield opener
    opener.close()


def optuna_state(ledger: TrialLedger, optuna_trial_number: int) -> TrialState:
    return ledger.study.study.trials[optuna_trial_number].state


def optuna_value(ledger: TrialLedger, optuna_trial_number: int) -> float | None:
    return ledger.study.study.trials[optuna_trial_number].value


def asked_identity(ledger: TrialLedger) -> TrialIdentity:
    """A new Optuna trial at VALUES, numbered as the next Trial."""
    optuna_trial_number, values = ledger.ask(VALUES)
    return TrialIdentity(ledger.reads.next_trial_number(), optuna_trial_number, values, 7)


def rendered_trial(ledger: TrialLedger) -> tuple[int, TrialIdentity]:
    """An asked, rendered and submitted Trial: (trial_id, identity)."""
    identity = asked_identity(ledger)
    job_name = f"job-{identity.trial_number}"
    trial_id = ledger.record_rendered(identity, job_name=job_name, config_hash="config", model_version="v1")
    ledger.record_submitted(trial_id, f"job-id-{identity.trial_number}")
    return trial_id, identity


def crash_on_tell(monkeypatch) -> None:
    def crash(self, optuna_trial_number, loss):
        raise StudyWriteCrash

    monkeypatch.setattr(minimiser.Minimiser, "tell", crash)


def assert_in_step(ledger: TrialLedger) -> None:
    """Every final Trial is told, and every Optuna trial asked has a database row."""
    assert ledger.study.running_numbers() <= {trial.optuna_trial_number for trial in ledger.reads.trials()}
    for trial in ledger.reads.trials():
        state = optuna_state(ledger, trial.optuna_trial_number)
        if trial.state == "complete":
            assert state == TrialState.COMPLETE
        elif trial.state in ("failed", "cancelled"):
            assert state == TrialState.FAIL
        else:
            assert state == TrialState.RUNNING


# Write order


def test_ask_writes_the_study_only(open_ledger):
    ledger = open_ledger()
    optuna_trial_number, values = ledger.ask(VALUES)
    assert values == VALUES
    assert optuna_state(ledger, optuna_trial_number) == TrialState.RUNNING
    assert ledger.reads.trials() == []


def test_rendered_and_submitted_write_the_database_only(open_ledger):
    ledger = open_ledger()
    trial_id, identity = rendered_trial(ledger)
    trial = ledger.reads.trial(trial_id)
    assert (trial.state, trial.job_id) == ("submitted", "job-id-1")
    assert trial.optuna_trial_number == identity.optuna_trial_number
    assert (trial.spec_hash, trial.seed) == (ledger.spec_hash, identity.seed)
    assert optuna_state(ledger, identity.optuna_trial_number) == TrialState.RUNNING


def test_complete_writes_both_stores(open_ledger):
    ledger = open_ledger()
    trial_id, identity = rendered_trial(ledger)
    ledger.record_complete(trial_id, identity, "default", 0.25, "ok", {})
    assert ledger.reads.trial(trial_id).state == "complete"
    assert optuna_value(ledger, identity.optuna_trial_number) == 0.25


def test_failed_writes_both_stores(open_ledger):
    ledger = open_ledger()
    trial_id, identity = rendered_trial(ledger)
    ledger.record_failed(trial_id, identity, "resource_limit", "walltime")
    trial = ledger.reads.trial(trial_id)
    assert (trial.state, trial.failure_class, trial.failure_reason) == ("failed", "resource_limit", "walltime")
    assert optuna_state(ledger, identity.optuna_trial_number) == TrialState.FAIL


def test_render_failed_writes_both_stores(open_ledger):
    ledger = open_ledger()
    identity = asked_identity(ledger)
    trial_id = ledger.record_render_failed(identity, job_name="job-1", failure_reason="bad template")
    trial = ledger.reads.trial(trial_id)
    assert (trial.state, trial.failure_reason) == ("failed", "bad template")
    assert optuna_state(ledger, identity.optuna_trial_number) == TrialState.FAIL


@pytest.mark.parametrize("ending", ["complete", "failed", "render_failed"])
def test_trial_end_writes_the_database_before_the_study(open_ledger, monkeypatch, ending):
    ledger = open_ledger()
    if ending == "render_failed":
        identity = asked_identity(ledger)
    else:
        trial_id, identity = rendered_trial(ledger)
    crash_on_tell(monkeypatch)
    with pytest.raises(StudyWriteCrash):
        if ending == "complete":
            ledger.record_complete(trial_id, identity, "default", 0.25, "ok", {})
        elif ending == "failed":
            ledger.record_failed(trial_id, identity, "resource_limit", "walltime")
        else:
            ledger.record_render_failed(identity, job_name="job-1", failure_reason="bad template")
    (trial,) = ledger.reads.trials()
    assert trial.state == ("complete" if ending == "complete" else "failed")
    assert optuna_state(ledger, identity.optuna_trial_number) == TrialState.RUNNING


# Study repair


def test_in_step_stores_need_no_repair(open_ledger):
    ledger = open_ledger()
    trial_id, identity = rendered_trial(ledger)
    ledger.record_complete(trial_id, identity, "default", 0.25, "ok", {})
    rendered_trial(ledger)
    assert open_ledger().sync_study() == []


def test_waiting_trial_is_told_fail(open_ledger):
    ledger = open_ledger()
    ledger.study.study.enqueue_trial(VALUES)  # crash between enqueue and ask
    ledger = open_ledger()
    repairs = ledger.sync_study()
    assert repairs == ["resume: Optuna trial 0 was enqueued but never asked; told FAIL"]
    assert optuna_state(ledger, 0) == TrialState.FAIL
    assert_in_step(ledger)
    optuna_trial_number, _ = ledger.ask()
    assert optuna_trial_number == 1


def test_ask_with_no_row_is_told_fail(open_ledger):
    ledger = open_ledger()
    optuna_trial_number, _ = ledger.ask(VALUES)  # crash before record_rendered
    ledger = open_ledger()
    repairs = ledger.sync_study()
    assert repairs == [f"resume: Optuna trial {optuna_trial_number} was asked but never recorded; told FAIL"]
    assert optuna_state(ledger, optuna_trial_number) == TrialState.FAIL
    assert ledger.reads.trials() == []
    assert_in_step(ledger)


@pytest.mark.parametrize("ending", ["complete", "failed"])
def test_final_trial_still_running_is_told_again(open_ledger, monkeypatch, ending):
    ledger = open_ledger()
    trial_id, identity = rendered_trial(ledger)
    with monkeypatch.context() as patch:
        crash_on_tell(patch)
        with pytest.raises(StudyWriteCrash):
            if ending == "complete":
                ledger.record_complete(trial_id, identity, "default", 0.25, "ok", {})
            else:
                ledger.record_failed(trial_id, identity, "resource_limit", "walltime")
    ledger = open_ledger()
    repairs = ledger.sync_study()
    assert repairs == [f"resume: trial 1 was {ending} but not told; told again"]
    assert_in_step(ledger)
    assert optuna_value(ledger, identity.optuna_trial_number) == (0.25 if ending == "complete" else None)


def test_replayed_tell_uses_the_loss_first_recorded(open_ledger, spec, monkeypatch):
    ledger = open_ledger()
    trial_id, identity = rendered_trial(ledger)
    with monkeypatch.context() as patch:
        crash_on_tell(patch)
        with pytest.raises(StudyWriteCrash):
            ledger.record_complete(trial_id, identity, "default", 0.25, "ok", {})
    open_ledger.close()
    with TrialStore(spec.paths.trial_root) as store:  # a later rescore by another evaluator
        ScoreLedger(store).record_score(trial_id, "other", 9.0, "ok", {})
    ledger = open_ledger()
    ledger.sync_study()
    assert optuna_value(ledger, identity.optuna_trial_number) == 0.25


def test_unfinished_trial_is_left_running(open_ledger):
    ledger = open_ledger()
    _, identity = rendered_trial(ledger)
    ledger = open_ledger()
    assert ledger.sync_study() == []
    assert optuna_state(ledger, identity.optuna_trial_number) == TrialState.RUNNING


def test_score_ledger_refuses_a_second_score_by_the_same_evaluator(open_ledger, spec):
    ledger = open_ledger()
    trial_id, identity = rendered_trial(ledger)
    ledger.record_complete(trial_id, identity, "default", 0.25, "ok", {})
    open_ledger.close()
    with TrialStore(spec.paths.trial_root) as store:
        scores = ScoreLedger(store)
        scores.record_score(trial_id, "other", 9.0, "ok", {})
        with pytest.raises(TrialStoreError, match="cannot score with evaluator other"):
            scores.record_score(trial_id, "other", 8.0, "ok", {})
        assert [(score.evaluator_id, score.loss) for score in scores.reads.scores()] == [("default", 0.25), ("other", 9.0)]
