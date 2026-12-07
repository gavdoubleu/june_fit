"""End-to-end failure handling of `june-fit fit`: classification, retries, breaker, first-Trial abort."""

import json
import sys
from pathlib import Path

import optuna
import yaml
from optuna.storages.journal import JournalFileBackend, JournalStorage

from june_fit import fit_loop, minimiser
from june_fit.backends import JobState, JobStatus, LocalBackend
from june_fit.cli import main
from june_fit.trial_store import TrialStore
from test_fit import write_model_fit

CRASHING_MODEL_SCRIPT = """\
import json, sys, yaml
if sys.argv[3] in open("crash_trials.txt").read().split():
    sys.exit("model crashed")
config = yaml.safe_load(open(sys.argv[1]))
json.dump({"x": config["x"], "k": config["k"]}, open(sys.argv[2], "w"))
"""


def write_crashing_fit(root: Path, crash_trials: list[str], n_trials: int = 4, **fields) -> Path:
    """The toy fit, but its model crashes for the named trial ids."""
    fit_path = write_model_fit(root, n_trials)
    (root / "model.py").write_text(CRASHING_MODEL_SCRIPT)
    (root / "crash_trials.txt").write_text("\n".join(crash_trials) + "\n")
    fit = yaml.safe_load(fit_path.read_text())
    fit["run"] += " {trial_id}"
    fit.update(fields)
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


class FlakyBackend(LocalBackend):
    """LocalBackend that reports the named jobs, once finished, as a chosen failure state."""

    def __init__(self, state_dir: Path, failing_jobs: dict[str, JobState]):
        super().__init__(state_dir)
        self.failing_jobs = failing_jobs
        self.job_names: dict[str, str] = {}

    def submit(self, job_script: Path, job_name: str) -> str:
        job_id = super().submit(job_script, job_name)
        self.job_names[job_id] = job_name
        return job_id

    def poll(self, job_id: str) -> JobStatus:
        status = super().poll(job_id)
        forced_state = self.failing_jobs.get(self.job_names.get(job_id))
        if status.state.finished and forced_state is not None:
            return JobStatus(forced_state, "simulated by test")
        return status


def use_flaky_backend(monkeypatch, failing_jobs: dict[str, JobState]) -> None:
    monkeypatch.setattr(fit_loop, "make_backend", lambda spec: FlakyBackend(spec.trial_root, failing_jobs))


def load_study(trial_root: Path) -> optuna.Study:
    storage = JournalStorage(JournalFileBackend(str(trial_root / "study.journal")))
    return optuna.load_study(study_name="toy", storage=storage)


def test_model_crash_is_failed_not_retried_and_told_fail(tmp_path):
    fit_path = write_crashing_fit(tmp_path, ["trial-0002"], n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert [trial.state for trial in trials] == ["complete", "failed", "complete", "complete"]
    crashed = trials[1]
    assert crashed.failure_class == "model" and "run command exited 1" in crashed.failure_reason
    assert all(trial.retry_of is None for trial in trials)
    assert trials[2].params != crashed.params
    study = load_study(tmp_path / "trials")
    assert study.trials[crashed.optuna_trial_number].state is optuna.trial.TrialState.FAIL


def test_infrastructure_failure_is_retried_with_same_params(tmp_path, monkeypatch):
    use_flaky_backend(monkeypatch, {"jf-toy-2": JobState.INFRA_FAILED})
    fit_path = write_crashing_fit(tmp_path, [], n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert [trial.state for trial in trials] == ["complete", "failed", "complete", "complete"]
    lost, retry = trials[1], trials[2]
    assert lost.failure_class == "infrastructure" and "infra_failed" in lost.failure_reason
    assert retry.retry_of == lost.id and retry.params == lost.params
    study = load_study(tmp_path / "trials")
    assert study.trials[lost.optuna_trial_number].state is optuna.trial.TrialState.FAIL
    assert study.trials[retry.optuna_trial_number].params == lost.params


def test_timeout_is_retried_once_then_model_failure(tmp_path, monkeypatch):
    use_flaky_backend(monkeypatch, {"jf-toy-2": JobState.TIMEOUT, "jf-toy-3": JobState.TIMEOUT})
    fit_path = write_crashing_fit(tmp_path, [], n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert [trial.state for trial in trials] == ["complete", "failed", "failed", "complete", "complete"]
    first, second, after = trials[1], trials[2], trials[3]
    assert first.failure_class == "timeout"
    assert second.retry_of == first.id and second.params == first.params
    assert second.failure_class == "model" and "timed out again" in second.failure_reason
    assert after.retry_of is None and after.params != first.params


def test_breaker_trips_after_failures_in_a_row_and_exits_non_zero(tmp_path, capsys):
    fit_path = write_crashing_fit(tmp_path, ["trial-0002", "trial-0003", "trial-0004", "trial-0005"], n_trials=6)
    assert main(["fit", str(fit_path)]) == 1
    assert "circuit breaker tripped after 3 failures in a row" in capsys.readouterr().err
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.state for trial in store.trials()] == ["complete", "failed", "failed", "failed"]


def test_breaker_counts_only_failures_in_a_row(tmp_path):
    fit_path = write_crashing_fit(tmp_path, ["trial-0002", "trial-0004", "trial-0006"], n_trials=4, circuit_breaker=2)
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        assert store.count_complete() == 4


def test_model_failure_of_first_trial_stops_fit_with_clear_message(tmp_path, capsys):
    fit_path = write_crashing_fit(tmp_path, ["trial-0001"], n_trials=4)
    assert main(["fit", str(fit_path)]) == 1
    error = capsys.readouterr().err
    assert "first Trial (initial values) failed" in error
    assert "run command exited 1" in error and str(tmp_path / "trials" / "trial-0001" / "job.err") in error
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.state for trial in store.trials()] == ["failed"]


def test_infrastructure_failure_of_first_trial_is_retried_not_aborted(tmp_path, monkeypatch):
    use_flaky_backend(monkeypatch, {"jf-toy-1": JobState.INFRA_FAILED})
    fit_path = write_crashing_fit(tmp_path, [], n_trials=2)
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert trials[1].retry_of == trials[0].id and trials[1].state == "complete"


DIVIDING_TEMPLATE = "x: {{ x }}\nk: {{ k }}\nrate: {{ 1 / (k - 3) }}\n"
DIVIDE_BY_ZERO_VALUES = {"x": 0.5, "k": 3}


def write_dividing_fit(root: Path, n_trials: int, **fields) -> Path:
    """The toy fit, but its template divides by (k - 3), so k = 3 fails to render."""
    fit_path = write_crashing_fit(root, [], n_trials=n_trials, **fields)
    (root / "templates" / "model.yaml").write_text(DIVIDING_TEMPLATE)
    return fit_path


def force_values_on_asks(monkeypatch, forced: dict[int, dict]) -> None:
    """Make the nth Minimiser.ask (counting from 1) propose the given values."""
    original_ask = minimiser.Minimiser.ask
    ask_count = 0

    def ask(self, fixed_values=None):
        nonlocal ask_count
        ask_count += 1
        return original_ask(self, forced.get(ask_count, fixed_values))

    monkeypatch.setattr(minimiser.Minimiser, "ask", ask)


def test_value_dependent_render_error_is_model_failure_and_fit_goes_on(tmp_path, monkeypatch, capsys):
    force_values_on_asks(monkeypatch, {2: DIVIDE_BY_ZERO_VALUES})
    fit_path = write_dividing_fit(tmp_path, n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    assert "trial-0002: model failure: render failed: model.yaml: ZeroDivisionError" in capsys.readouterr().out
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert [trial.state for trial in trials] == ["complete", "failed", "complete", "complete"]
    unrendered = trials[1]
    assert unrendered.params == DIVIDE_BY_ZERO_VALUES and unrendered.failure_class == "model"
    assert "ZeroDivisionError" in unrendered.failure_reason
    assert unrendered.job_id is None and unrendered.config_hash is None
    assert all(trial.retry_of is None for trial in trials)
    assert not (tmp_path / "trials" / "trial-0002").exists()
    study = load_study(tmp_path / "trials")
    assert study.trials[unrendered.optuna_trial_number].state is optuna.trial.TrialState.FAIL
    assert not study.get_trials(states=(optuna.trial.TrialState.RUNNING,))


def test_render_errors_count_towards_breaker(tmp_path, monkeypatch, capsys):
    force_values_on_asks(monkeypatch, {ask: DIVIDE_BY_ZERO_VALUES for ask in (2, 3, 4)})
    fit_path = write_dividing_fit(tmp_path, n_trials=6)
    assert main(["fit", str(fit_path)]) == 1
    assert "circuit breaker tripped after 3 failures in a row" in capsys.readouterr().err
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.state for trial in store.trials()] == ["complete", "failed", "failed", "failed"]
    assert not load_study(tmp_path / "trials").get_trials(states=(optuna.trial.TrialState.RUNNING,))


def test_render_error_of_first_trial_stops_fit_with_clear_message(tmp_path, capsys):
    fit_path = write_dividing_fit(tmp_path, n_trials=3)
    fit = yaml.safe_load(fit_path.read_text())
    fit["params"]["k"]["initial"] = 3
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    assert main(["fit", str(fit_path)]) == 1
    error = capsys.readouterr().err
    assert "first Trial (initial values) failed" in error and "ZeroDivisionError" in error
    assert "job.err" not in error
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.state for trial in store.trials()] == ["failed"]
    assert not (tmp_path / "trials" / "trial-0001").exists()
