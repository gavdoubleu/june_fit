"""End-to-end behaviour of `june-fit fit --new-study`: a fresh Study in the same Trial database."""

import signal
import time

import optuna
import pytest
import yaml
from optuna.storages.journal import JournalFileBackend, JournalStorage
from optuna.trial import TrialState

from june_fit.cli import main
from june_fit.trial_store import TrialStore
from test_fit import INITIAL, write_model_fit
from test_rescore import NEW_EVALUATOR_SCRIPT, expected_new_loss
from test_resume import start_fitter, started_but_unfinished, wait_for_runs, write_logging_fit


def edit_fit(fit_path, change) -> None:
    fit = yaml.safe_load(fit_path.read_text())
    change(fit)
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))


def load_study(fit_path, study_name):
    journal = str(fit_path.parent / "trials" / "study.journal")
    return optuna.load_study(study_name=study_name, storage=JournalStorage(JournalFileBackend(journal)))


def trials_of(fit_path):
    with TrialStore(fit_path.parent / "trials") as store:
        return store.trials()


def study_snapshot(fit_path, study_name):
    """A Study's trials in the journal and its rows in the Trial database."""
    journal_trials = [
        (trial.number, trial.state, trial.value, trial.params) for trial in load_study(fit_path, study_name).trials
    ]
    rows = [trial for trial in trials_of(fit_path) if trial.study_name == study_name]
    return journal_trials, rows


@pytest.fixture
def rescored_fit(tmp_path, capsys):
    """A 3-Trial fit, rescored under a changed evaluator; n_trials then set to 2 for the new Study."""
    fit_path = write_model_fit(tmp_path, n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    (tmp_path / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT)
    assert main(["rescore", str(fit_path)]) == 0
    edit_fit(fit_path, lambda fit: fit["minimiser"].update(n_trials=2))
    capsys.readouterr()
    return fit_path


def test_after_a_spec_change_new_study_runs_a_fresh_study_where_resume_is_refused(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path, n_trials=2)
    assert main(["fit", str(fit_path)]) == 0
    edit_fit(fit_path, lambda fit: fit.update(run=fit["run"] + " --verbose"))
    capsys.readouterr()
    assert main(["fit", str(fit_path)]) == 1
    assert "spec hash" in capsys.readouterr().err

    assert main(["fit", str(fit_path), "--new-study"]) == 0

    assert "seeded 0 Trial(s)" in capsys.readouterr().out
    trials = trials_of(fit_path)
    assert [trial.study_name for trial in trials] == ["toy", "toy", "toy-2", "toy-2"]
    assert [trial.trial_number for trial in trials] == [1, 2, 3, 4]
    assert trials[2].params == INITIAL, "the new Study opens with a smoke run of the initial values"
    assert [trial.state for trial in load_study(fit_path, "toy-2").trials] == [TrialState.COMPLETE] * 2


def test_after_rescore_new_study_is_seeded_with_rescored_trials_then_runs_new_ones(rescored_fit, capsys):
    fit_path = rescored_fit
    old_trials = trials_of(fit_path)

    assert main(["fit", str(fit_path), "--new-study"]) == 0

    assert "seeded 3 Trial(s)" in capsys.readouterr().out
    new_study = load_study(fit_path, "toy-2")
    seeds, run = new_study.trials[:3], new_study.trials[3:]
    assert [seed.state for seed in seeds] == [TrialState.COMPLETE] * 3
    assert [seed.params for seed in seeds] == [trial.params for trial in old_trials]
    assert [seed.value for seed in seeds] == pytest.approx([expected_new_loss(trial.params) for trial in old_trials])
    assert [trial.state for trial in run] == [TrialState.COMPLETE] * 2, "n_trials counts new Trials, not seeds"
    new_rows = [trial for trial in trials_of(fit_path) if trial.study_name == "toy-2"]
    assert [trial.trial_number for trial in new_rows] == [4, 5]
    assert new_rows[0].params == INITIAL


def test_new_study_does_not_replay_the_random_draws_of_the_earlier_study(rescored_fit):
    fit_path = rescored_fit
    edit_fit(fit_path, lambda fit: fit["minimiser"].update(n_trials=3))

    assert main(["fit", str(fit_path), "--new-study"]) == 0

    trials = trials_of(fit_path)
    earlier_params = [trial.params for trial in trials if trial.study_name == "toy"]
    sampled_params = [trial.params for trial in trials if trial.study_name == "toy-2"][1:]
    assert sampled_params, "the new Study samples after its smoke run"
    assert not [params for params in sampled_params if params in earlier_params], "fresh draws, not seeds again"


def test_new_study_leaves_the_old_study_untouched(rescored_fit):
    fit_path = rescored_fit
    before = study_snapshot(fit_path, "toy")
    assert main(["fit", str(fit_path), "--new-study"]) == 0
    assert study_snapshot(fit_path, "toy") == before


def test_new_study_seeds_only_trials_with_the_current_spec_hash(rescored_fit, capsys):
    fit_path = rescored_fit
    edit_fit(fit_path, lambda fit: fit.update(run=fit["run"] + " --verbose"))
    assert main(["fit", str(fit_path), "--new-study"]) == 0
    output = capsys.readouterr().out
    assert "seeded 0 Trial(s)" in output and "3 with another spec hash" in output
    assert len(load_study(fit_path, "toy-2").trials) == 2


def test_evaluator_change_without_rescore_seeds_nothing_and_hints_at_rescore(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path, n_trials=2)
    assert main(["fit", str(fit_path)]) == 0
    (tmp_path / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT)
    capsys.readouterr()
    assert main(["fit", str(fit_path), "--new-study"]) == 0
    output = capsys.readouterr().out
    assert "seeded 0 Trial(s)" in output
    assert "2 complete Trial(s) with this spec are unscored by evaluator" in output and "run rescore first" in output


def test_plain_fit_after_new_study_resumes_the_new_study(rescored_fit):
    fit_path = rescored_fit
    assert main(["fit", str(fit_path), "--new-study"]) == 0
    edit_fit(fit_path, lambda fit: fit["minimiser"].update(n_trials=3))
    assert main(["fit", str(fit_path)]) == 0
    assert [trial.study_name for trial in trials_of(fit_path)][3:] == ["toy-2"] * 3
    assert len(load_study(fit_path, "toy").trials) == 3
    assert len(load_study(fit_path, "toy-2").trials) == 3 + 3


def test_second_new_study_starts_a_third_study(rescored_fit):
    fit_path = rescored_fit
    assert main(["fit", str(fit_path), "--new-study"]) == 0
    assert main(["fit", str(fit_path), "--new-study"]) == 0
    assert [trial.study_name for trial in trials_of(fit_path)][3:] == ["toy-2"] * 2 + ["toy-3"] * 2


def test_new_study_with_no_study_yet_is_an_ordinary_first_fit(tmp_path):
    fit_path = write_model_fit(tmp_path, n_trials=2)
    assert main(["fit", str(fit_path), "--new-study"]) == 0
    assert [trial.study_name for trial in trials_of(fit_path)] == ["toy", "toy"]


def test_new_study_is_refused_while_trials_are_still_running(tmp_path, capsys):
    fit_path = write_logging_fit(tmp_path, n_trials=4, sleeps={"trial-0001": 0.1, "default": 1.5})
    fitter = start_fitter(fit_path)
    wait_for_runs(tmp_path, 2)
    fitter.send_signal(signal.SIGINT)
    fitter.communicate(timeout=20)
    assert fitter.returncode == 130 and started_but_unfinished(tmp_path)
    capsys.readouterr()

    assert main(["fit", str(fit_path), "--new-study"]) == 1

    error = capsys.readouterr().err
    assert "still running" in error and "resume" in error
    assert {trial.study_name for trial in trials_of(fit_path)} == {"toy"}
    time.sleep(2.0)  # let the detached jobs finish before tmp_path is removed


def copy_spec(fit_path, name):
    """A copy of fit.yaml beside it, so its relative paths resolve the same."""
    copy = fit_path.parent / name
    copy.write_text(fit_path.read_text())
    return copy


def test_seed_from_an_earlier_spec_that_differs_only_in_bounds_seeds_its_trials(rescored_fit, capsys):
    fit_path = rescored_fit
    old_spec = copy_spec(fit_path, "fit_old.yaml")
    old_trials = trials_of(fit_path)
    edit_fit(fit_path, lambda fit: fit["params"]["x"].update(bounds=[-1.0, 2.0]))

    assert main(["fit", str(fit_path), "--new-study", "--seed-from", str(old_spec)]) == 0

    assert "seeded 3 Trial(s)" in capsys.readouterr().out
    new_study = load_study(fit_path, "toy-2")
    assert [seed.params for seed in new_study.trials[:3]] == [trial.params for trial in old_trials]
    assert [seed.value for seed in new_study.trials[:3]] == pytest.approx(
        [expected_new_loss(trial.params) for trial in old_trials]
    )
    assert new_study.trials[3].distributions["x"].low == -1.0, "the new Study samples in the new bounds"
    assert len(new_study.trials) == 3 + 2


def test_seed_from_skips_trials_outside_the_new_bounds(rescored_fit, capsys):
    fit_path = rescored_fit
    old_spec = copy_spec(fit_path, "fit_old.yaml")
    outside = [trial for trial in trials_of(fit_path) if not 0.0 <= trial.params["k"] <= 1]
    assert outside, "the fixture needs a Trial with k > 1"
    edit_fit(fit_path, lambda fit: fit["params"]["k"].update(bounds=[0, 1], initial=1))

    assert main(["fit", str(fit_path), "--new-study", "--seed-from", str(old_spec)]) == 0

    output = capsys.readouterr().out
    assert f"seeded {3 - len(outside)} Trial(s)" in output
    assert f"not seeded: {len(outside)} outside the current bounds" in output


def test_seed_from_a_spec_that_differs_in_more_than_bounds_is_refused(rescored_fit, capsys):
    fit_path = rescored_fit
    old_spec = copy_spec(fit_path, "fit_old.yaml")
    edit_fit(fit_path, lambda fit: fit.update(run=fit["run"] + " --verbose"))

    assert main(["fit", str(fit_path), "--new-study", "--seed-from", str(old_spec)]) == 1

    error = capsys.readouterr().err
    assert "--seed-from" in error and "more than parameter bounds" in error
    assert {trial.study_name for trial in trials_of(fit_path)} == {"toy"}, "no new Study is started"


def test_seed_from_without_new_study_is_a_usage_error(rescored_fit):
    with pytest.raises(SystemExit):
        main(["fit", str(rescored_fit), "--seed-from", str(rescored_fit)])
