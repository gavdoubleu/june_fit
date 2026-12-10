"""End-to-end behaviour of `june-fit rescore`: a changed evaluator scores finished Trials without rerunning the model."""

import json
from types import SimpleNamespace

import pytest
import yaml

from june_fit.cli import main
from june_fit.rescore import spec_hash_warnings
from june_fit.trial_store import TrialStore
from test_fit import INITIAL, write_model_fit

# Scores the same output ten times as harshly, so the new losses are easy to tell from the old.
NEW_EVALUATOR_SCRIPT = """\
import json, sys
output = json.load(open(sys.argv[1]))
loss = 10 * ((output["x"] - 0.3) ** 2 + 0.01 * (output["k"] - 2) ** 2)
json.dump({"loss": loss, "status": "ok"}, open(sys.argv[2], "w"))
"""

# Rescoring must never run the model: if it does, this marks it and fails the job.
MODEL_RERUN_GUARD = """\
import pathlib, sys
pathlib.Path(__file__).with_name("model_rerun").touch()
sys.exit("model rerun during rescore")
"""


def expected_new_loss(params):
    return 10 * ((params["x"] - 0.3) ** 2 + 0.01 * (params["k"] - 2) ** 2)


def best_json(capsys, fit_path):
    capsys.readouterr()
    assert main(["best", str(fit_path), "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def trial_root_snapshot(fit_path):
    trial_root = fit_path.parent / "trials"
    with TrialStore(trial_root) as store:
        trials = store.trials()
    return {
        "trials": trials,
        "journal": (trial_root / "study.journal").read_bytes(),
        "results": {path: path.read_bytes() for path in trial_root.glob("trial-*/result.json")},
        "logs": {path: path.read_bytes() for path in trial_root.glob("trial-*/job.*")},
    }


@pytest.fixture
def rescored_fit(tmp_path, capsys):
    """A 3-Trial fit, then a changed evaluator and a rescore; returns the fit path and what was there before."""
    fit_path = write_model_fit(tmp_path, n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    old_evaluator = best_json(capsys, fit_path)["evaluator_id"]
    before = trial_root_snapshot(fit_path)
    (tmp_path / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT)
    (tmp_path / "model.py").write_text(MODEL_RERUN_GUARD)
    capsys.readouterr()
    exit_code = main(["rescore", str(fit_path)])
    return fit_path, old_evaluator, before, exit_code


def test_rescore_scores_every_complete_trial_under_the_new_evaluator(rescored_fit, capsys):
    fit_path, old_evaluator, _, exit_code = rescored_fit
    assert exit_code == 0
    best = best_json(capsys, fit_path)
    assert best["evaluator_id"] != old_evaluator
    assert best["unscored"] == []
    assert best["other_evaluators"] == {old_evaluator: 3}
    with TrialStore(fit_path.parent / "trials") as store:
        trials = {trial.id: trial for trial in store.trials()}
        new_scores = [score for score in store.scores() if score.evaluator_id == best["evaluator_id"]]
    assert sorted(score.trial_id for score in new_scores) == sorted(trials)
    for score in new_scores:
        assert score.loss == pytest.approx(expected_new_loss(trials[score.trial_id].params))
    assert best["best"]["loss"] == pytest.approx(min(score.loss for score in new_scores))


def test_rescore_reruns_no_model_adds_no_trial_and_leaves_study_and_trial_files_alone(rescored_fit):
    fit_path, _, before, exit_code = rescored_fit
    assert exit_code == 0
    assert not (fit_path.parent / "model_rerun").exists()
    after = trial_root_snapshot(fit_path)
    assert after["trials"] == before["trials"]
    assert after["journal"] == before["journal"]
    assert after["results"] == before["results"]
    assert after["logs"] == before["logs"]


def test_rescore_writes_its_result_and_logs_in_the_rescore_dir(rescored_fit, capsys):
    fit_path, _, _, _ = rescored_fit
    new_evaluator = best_json(capsys, fit_path)["evaluator_id"]
    rescore_dir = fit_path.parent / "trials" / "trial-0001" / "rescore" / new_evaluator
    assert json.loads((rescore_dir / "result.json").read_text())["loss"] == pytest.approx(expected_new_loss(INITIAL))
    assert json.loads((rescore_dir / "exit_codes.json").read_text()) == {"run": 0, "evaluate": 0}
    assert (rescore_dir / "job.out").is_file() and (rescore_dir / "job.err").is_file()
    assert "model.py" not in (rescore_dir / "job.sh").read_text()


def test_second_rescore_with_the_same_evaluator_does_nothing(rescored_fit, capsys):
    fit_path, _, _, _ = rescored_fit
    capsys.readouterr()
    assert main(["rescore", str(fit_path)]) == 0
    assert "rescored 0 Trial(s)" in capsys.readouterr().out


@pytest.fixture
def finished_fit(tmp_path):
    fit_path = write_model_fit(tmp_path, n_trials=2)
    assert main(["fit", str(fit_path)]) == 0
    return fit_path


def current_evaluator(capsys, fit_path):
    capsys.readouterr()
    main(["status", str(fit_path), "--json"])
    return json.loads(capsys.readouterr().out)["evaluator_id"]


def test_failed_evaluation_is_reported_left_unscored_and_exits_non_zero(finished_fit, capsys):
    # Fails only for Trial 2's output, so Trial 1 is still scored.
    (finished_fit.parent / "evaluate.py").write_text(
        "import sys\nif 'trial-0002' in sys.argv[1]: sys.exit(3)\n" + NEW_EVALUATOR_SCRIPT
    )
    capsys.readouterr()
    assert main(["rescore", str(finished_fit)]) == 1
    output = capsys.readouterr()
    assert "rescored 1 Trial(s)" in output.out
    assert "trial 2: evaluate command exited 3" in output.err and "job.err" in output.err
    status = json.loads((main(["status", str(finished_fit), "--json"]), capsys.readouterr().out)[1])
    assert status["unscored"] == [2] and [entry["trial_number"] for entry in status["top"]] == [1]


def test_rescore_dir_left_without_a_job_is_cleared_and_run_again(finished_fit, capsys):
    (finished_fit.parent / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT)
    evaluator = current_evaluator(capsys, finished_fit)
    leftover = finished_fit.parent / "trials" / "trial-0001" / "rescore" / evaluator
    leftover.mkdir(parents=True)
    (leftover / "result.json").write_text('{"loss": 1e9, "status": "ok"}')
    assert main(["rescore", str(finished_fit)]) == 0
    best = best_json(capsys, finished_fit)
    assert best["unscored"] == [] and best["best"]["loss"] < 1e9


def test_rescore_refuses_while_a_fitter_holds_the_lock(finished_fit, capsys):
    (finished_fit.parent / "trials" / "fit.lock").write_text("another-host:1\n")
    capsys.readouterr()
    assert main(["rescore", str(finished_fit)]) == 1
    assert "fit is locked by another-host:1" in capsys.readouterr().err


def test_rescore_without_trial_database_fails_clearly(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path)
    assert main(["rescore", str(fit_path)]) == 1
    assert "no Trial database" in capsys.readouterr().err


def test_failed_rescore_is_rescored_once_the_cause_is_fixed(finished_fit, capsys):
    # Fails while a data file is missing; the evaluator script and command are unchanged, so is its evaluator_id.
    missing_data = finished_fit.parent / "missing_data"
    missing_data.write_text("")
    (finished_fit.parent / "evaluate.py").write_text(
        "import pathlib, sys\nif pathlib.Path(__file__).with_name('missing_data').exists(): sys.exit(3)\n"
        + NEW_EVALUATOR_SCRIPT
    )
    assert main(["rescore", str(finished_fit)]) == 1
    missing_data.unlink()
    capsys.readouterr()
    assert main(["rescore", str(finished_fit)]) == 0
    output = capsys.readouterr().out
    assert "trial 1: discarding rescore job" in output and "left by an earlier rescore; running again" in output
    assert "rescored 2 Trial(s)" in output


def test_rescore_job_left_running_by_an_interrupted_rescore_is_cancelled_and_run_again(finished_fit, capsys):
    from june_fit import fit_spec, trial_frame
    from june_fit.backends import LocalBackend
    from june_fit.evaluator import Evaluator

    (finished_fit.parent / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT)
    spec = fit_spec.load(finished_fit)
    evaluator = Evaluator.of(spec)
    with TrialStore(spec.paths.trial_root) as store:
        first_trial = store.trials()[0]
        token = store.fit_token().token
    rescore_dir = trial_frame.prepare_rescore(spec, first_trial, evaluator)
    rescore_dir.job_script.write_text("sleep 600\n")
    job_name = trial_frame.rescore_job_name(spec, token, first_trial.trial_number, evaluator.id)
    leftover_backend = LocalBackend(spec.paths.trial_root)
    job_id = leftover_backend.submit(rescore_dir.job_files(), job_name)
    capsys.readouterr()
    assert main(["rescore", str(finished_fit)]) == 0
    output = capsys.readouterr().out
    assert f"trial 1: discarding rescore job {job_id} left by an earlier rescore; running again" in output
    assert "rescored 2 Trial(s)" in output
    assert not leftover_backend.is_alive(job_id)
    first_score = best_json(capsys, finished_fit)
    assert first_score["unscored"] == []


# Multiplies the toy loss by the scale passed on its command line, so a changed scale run_var shows in the losses.
SCALED_EVALUATOR_SCRIPT = """\
import json, sys
output = json.load(open(sys.argv[1]))
loss = float(sys.argv[3]) * ((output["x"] - 0.3) ** 2 + 0.01 * (output["k"] - 2) ** 2)
json.dump({"loss": loss, "status": "ok"}, open(sys.argv[2], "w"))
"""


def set_loss_scale(fit_path, scale):
    fit = yaml.safe_load(fit_path.read_text())
    fit["run_vars"]["loss_scale"] = scale
    fit["evaluate"] = "{python} evaluate.py {trial_dir}/output.json {result_path} {loss_scale}"
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))


def test_changed_run_var_in_evaluate_command_rescores_every_trial_and_warns_of_spec_hash_change(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path, n_trials=2)
    (tmp_path / "evaluate.py").write_text(SCALED_EVALUATOR_SCRIPT)
    set_loss_scale(fit_path, 1)
    assert main(["fit", str(fit_path)]) == 0
    old_evaluator = best_json(capsys, fit_path)["evaluator_id"]
    set_loss_scale(fit_path, 10)
    capsys.readouterr()
    assert main(["rescore", str(fit_path)]) == 0
    output = capsys.readouterr().out
    assert "rescored 2 Trial(s)" in output
    assert "warning: Trials 1, 2 ran under spec hash" in output
    best = best_json(capsys, fit_path)
    assert best["evaluator_id"] != old_evaluator and best["unscored"] == []
    assert best["best"]["loss"] == pytest.approx(expected_new_loss(best["best"]["params"]))


def test_rescore_under_the_spec_trials_ran_with_gives_no_spec_hash_warning(rescored_fit, capsys):
    fit_path, _, _, _ = rescored_fit
    (fit_path.parent / "evaluate.py").write_text(NEW_EVALUATOR_SCRIPT.replace("10 *", "20 *"))
    capsys.readouterr()
    assert main(["rescore", str(fit_path)]) == 0
    output = capsys.readouterr().out
    assert "rescored 3 Trial(s)" in output and "spec hash" not in output


def stored_trial(trial_number, spec_hash):
    return SimpleNamespace(trial_number=trial_number, spec_hash=spec_hash)


def test_spec_hash_warnings_group_by_old_hash_cap_trial_numbers_and_skip_unknown_hashes():
    trials = [stored_trial(number, "old-a") for number in range(1, 14)]
    trials += [stored_trial(20, "old-b"), stored_trial(21, None), stored_trial(22, "current")]
    warnings = spec_hash_warnings(trials, "current")
    assert len(warnings) == 2
    assert warnings[0].startswith(
        "warning: Trials 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 (+3 more) ran under spec hash old-a, not current:"
    )
    assert warnings[1].startswith("warning: Trial 20 ran under spec hash old-b, not current:")
    assert "may not match" in warnings[1]



# The rescore of Trial 1 waits for a `release` file in workdir, so the test can edit the evaluator mid-rescore.
GATED_EVALUATOR_SCRIPT = """\
import os, sys, time
if "trial-0001" in sys.argv[1]:
    open("started-trial-0001", "w").close()
    while not os.path.exists("release"):
        time.sleep(0.02)
""" + NEW_EVALUATOR_SCRIPT


def test_evaluator_edited_mid_rescore_stops_starting_rescores_and_exits_non_zero(tmp_path, capsys):
    import subprocess
    import sys

    from test_evaluator_drift import edit_evaluator, wait_for

    fit_path = write_model_fit(tmp_path, n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    (tmp_path / "evaluate.py").write_text(GATED_EVALUATOR_SCRIPT)
    rescorer = subprocess.Popen(
        [sys.executable, "-m", "june_fit.cli", "rescore", str(fit_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    wait_for(lambda: (tmp_path / "started-trial-0001").exists())
    old_id = current_evaluator(capsys, fit_path)
    edit_evaluator(tmp_path)
    new_id = current_evaluator(capsys, fit_path)
    (tmp_path / "release").touch()
    output, error = rescorer.communicate(timeout=60)
    assert rescorer.returncode == 1, error
    assert f"rescored 1 Trial(s) with evaluator {old_id}" in output, "Trial 1 ran the old evaluator, so is scored"
    assert f"june-fit rescore: evaluator changed during the rescore ({old_id} → {new_id}); run rescore again" in error
    assert not list((tmp_path / "trials").glob("trial-000[23]/rescore")), "no rescore started after the change"

    assert main(["rescore", str(fit_path)]) == 0
    assert best_json(capsys, fit_path)["unscored"] == []
