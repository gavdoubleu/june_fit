"""Evaluator drift guard (ADR-0002): each job records the Evaluator that ran, and its score is keyed by that."""

import json
import signal
import subprocess
import sys
import time
from pathlib import Path

import yaml

from june_fit.cli import main
from june_fit.evaluator import recorded_evaluator_id
from june_fit.trial_dir import JobDir
from june_fit.trial_store import TrialStore
from test_fit import write_model_fit

GATED_MODEL_SCRIPT = """\
import json, os, sys, time, yaml
open(f"started-{sys.argv[3]}", "w").close()
while sys.argv[3] != "trial-0001" and not os.path.exists("release"):
    time.sleep(0.02)
config = yaml.safe_load(open(sys.argv[1]))
json.dump({"x": config["x"], "k": config["k"]}, open(sys.argv[2], "w"))
"""


def write_gated_fit(root: Path, n_trials: int, max_concurrent: int) -> Path:
    """The toy fit, but every run after Trial 1 waits for a `release` file in workdir before finishing."""
    fit_path = write_model_fit(root, n_trials)
    (root / "model.py").write_text(GATED_MODEL_SCRIPT)
    fit = yaml.safe_load(fit_path.read_text())
    fit["run"] += " {trial_id}"
    fit["execution"]["max_concurrent"] = max_concurrent
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


def start_fitter(fit_path: Path) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "june_fit.cli", "fit", str(fit_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def wait_for(condition, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise TimeoutError("condition not met")
        time.sleep(0.02)


def edit_evaluator(root: Path) -> None:
    """Change the evaluator script's bytes, not what it computes."""
    with (root / "evaluate.py").open("a") as script:
        script.write("# edited\n")


def test_unchanged_evaluator_is_recorded_in_every_trial_dir_and_keys_its_score(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path, n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    capsys.readouterr()
    assert main(["best", str(fit_path), "--json"]) == 0
    fit_evaluator = json.loads(capsys.readouterr().out)["evaluator_id"]
    trial_dirs = sorted((tmp_path / "trials").glob("trial-*"))
    assert len(trial_dirs) == 3
    for trial_dir in trial_dirs:
        job_dir = JobDir(trial_dir)
        assert job_dir.evaluator_command.is_file()
        assert job_dir.evaluator_script.read_bytes() == (tmp_path / "evaluate.py").read_bytes()
        assert recorded_evaluator_id(job_dir) == fit_evaluator
    with TrialStore(tmp_path / "trials") as store:
        assert {score.evaluator_id for score in store.scores()} == {fit_evaluator}


def test_evaluator_edited_mid_fit_scores_drained_trials_under_new_id_and_stops(tmp_path):
    fit_path = write_gated_fit(tmp_path, n_trials=6, max_concurrent=2)
    fitter = start_fitter(fit_path)
    wait_for(lambda: (tmp_path / "started-trial-0002").exists() and (tmp_path / "started-trial-0003").exists())
    edit_evaluator(tmp_path)
    (tmp_path / "release").touch()
    output, error = fitter.communicate(timeout=60)
    assert fitter.returncode == 1, error

    trial_root = tmp_path / "trials"
    old_id = recorded_evaluator_id(JobDir(trial_root / "trial-0001"))
    new_id = recorded_evaluator_id(JobDir(trial_root / "trial-0002"))
    assert old_id != new_id
    assert f"evaluator changed during the fit ({old_id} → {new_id}); stopped submitting." in error
    for trial_name in ("trial-0002", "trial-0003"):
        assert f"{trial_name}: evaluator changed during the fit ({old_id} → {new_id}); scored under {new_id}" in output
    assert sorted(path.name for path in trial_root.glob("trial-*")) == ["trial-0001", "trial-0002", "trial-0003"]
    with TrialStore(trial_root) as store:
        assert [trial.state for trial in store.trials()] == ["complete"] * 3
        evaluator_by_trial = {score.trial_id: score.evaluator_id for score in store.scores()}
        assert len(store.scores()) == 3, "one score per Trial: the one the Study was told"
        assert sorted(evaluator_by_trial.values()) == sorted([old_id, new_id, new_id])


def test_symlinked_evaluator_re_pointed_mid_fit_is_detected(tmp_path):
    fit_path = write_gated_fit(tmp_path, n_trials=6, max_concurrent=2)
    (tmp_path / "evaluate.py").rename(tmp_path / "evaluate_v1.py")
    (tmp_path / "evaluate.py").symlink_to("evaluate_v1.py")
    (tmp_path / "evaluate_v2.py").write_text((tmp_path / "evaluate_v1.py").read_text() + "# v2\n")
    fitter = start_fitter(fit_path)
    wait_for(lambda: (tmp_path / "started-trial-0002").exists() and (tmp_path / "started-trial-0003").exists())
    (tmp_path / "evaluate.py").unlink()
    (tmp_path / "evaluate.py").symlink_to("evaluate_v2.py")
    (tmp_path / "release").touch()
    _, error = fitter.communicate(timeout=60)
    assert fitter.returncode == 1, error
    trial_root = tmp_path / "trials"
    assert JobDir(trial_root / "trial-0002").evaluator_script.read_bytes() == (tmp_path / "evaluate_v2.py").read_bytes()
    assert "evaluator changed during the fit" in error


def test_resume_after_evaluator_edit_continues_and_scores_reattached_trials_under_what_ran(tmp_path):
    fit_path = write_gated_fit(tmp_path, n_trials=4, max_concurrent=2)
    fitter = start_fitter(fit_path)
    trial_root = tmp_path / "trials"
    wait_for(lambda: (tmp_path / "started-trial-0003").exists())
    fitter.send_signal(signal.SIGINT)
    fitter.communicate(timeout=20)
    assert fitter.returncode == 130
    (tmp_path / "release").touch()
    for trial_name in ("trial-0002", "trial-0003"):
        wait_for(lambda: JobDir(trial_root / trial_name).exit_codes.exists())
    old_id = recorded_evaluator_id(JobDir(trial_root / "trial-0001"))
    edit_evaluator(tmp_path)

    resumed = start_fitter(fit_path)
    output, error = resumed.communicate(timeout=60)
    assert resumed.returncode == 0, error
    assert "evaluator changed during the fit" not in output + error, "reattached Trials ran what they were prepared under"
    new_id = recorded_evaluator_id(JobDir(trial_root / "trial-0004"))
    assert new_id != old_id
    assert f"resume: evaluator changed since trial 1 ({old_id} → {new_id})" in output
    with TrialStore(trial_root) as store:
        evaluator_by_trial = {score.trial_id: score.evaluator_id for score in store.scores()}
        assert sorted(evaluator_by_trial.values()) == sorted([old_id, old_id, old_id, new_id])
        assert [trial.state for trial in store.trials()].count("complete") == 4


def test_evaluator_script_missing_at_evaluate_is_a_model_failure(tmp_path):
    fit_path = write_gated_fit(tmp_path, n_trials=2, max_concurrent=2)
    fitter = start_fitter(fit_path)
    wait_for(lambda: (tmp_path / "started-trial-0002").exists())
    (tmp_path / "evaluate.py").unlink()
    (tmp_path / "release").touch()
    fitter.communicate(timeout=60)
    trial_dir = JobDir(tmp_path / "trials" / "trial-0002")
    assert json.loads(trial_dir.exit_codes.read_text()) == {"run": 0, "evaluate": 1}, "copy failed; evaluate not run"
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.state for trial in store.trials()][1] == "failed"
