"""End-to-end behaviour of `june-fit fit` and `best` through the real LocalBackend."""

import json
import re
import sys
from pathlib import Path

import optuna
import pytest
import yaml
from optuna.storages.journal import JournalFileBackend, JournalStorage

from june_fit.cli import main
from june_fit.trial_store import FINAL_STATES, TrialStore

MODEL_SCRIPT = """\
import json, sys, yaml
config = yaml.safe_load(open(sys.argv[1]))
json.dump({"x": config["x"], "k": config["k"]}, open(sys.argv[2], "w"))
"""

EVALUATOR_SCRIPT = """\
import json, sys
output = json.load(open(sys.argv[1]))
loss = (output["x"] - 0.3) ** 2 + 0.01 * (output["k"] - 2) ** 2
json.dump({"loss": loss, "status": "ok"}, open(sys.argv[2], "w"))
"""

INITIAL = {"x": 0.9, "k": 8}
INITIAL_LOSS = (0.9 - 0.3) ** 2 + 0.01 * (8 - 2) ** 2


def write_model_fit(root: Path, n_trials: int = 6) -> Path:
    """A fit dir whose model is a deterministic function of x and k; loss is minimal at x=0.3, k=2."""
    (root / "templates").mkdir(parents=True)
    (root / "templates" / "model.yaml").write_text("x: {{ x }}\nk: {{ k }}\n")
    (root / "model.py").write_text(MODEL_SCRIPT)
    (root / "evaluate.py").write_text(EVALUATOR_SCRIPT)
    fit = {
        "name": "toy",
        "templates": "templates",
        "render_glob": ["*.yaml"],
        "seed": 7,
        "params": {
            "x": {"bounds": [0.0, 1.0], "initial": INITIAL["x"]},
            "k": {"bounds": [0, 10], "type": "int", "initial": INITIAL["k"]},
        },
        "run_vars": {"python": sys.executable},
        "run": "{python} model.py {config_dir}/model.yaml {trial_dir}/output.json",
        "evaluate": "{python} evaluate.py {trial_dir}/output.json {trial_dir}/result.json",
        "execution": {"backend": "local", "max_concurrent": 1, "poll_interval": 0.02},
        "minimiser": {"sampler": "GPSampler", "n_trials": n_trials},
        "model_version_command": "echo toy-model 1.2",
    }
    fit_path = root / "fit.yaml"
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


@pytest.fixture(scope="module")
def finished_fit(tmp_path_factory) -> Path:
    """One complete fit, shared by the tests that inspect its results."""
    fit_path = write_model_fit(tmp_path_factory.mktemp("fit"))
    assert main(["fit", str(fit_path)]) == 0
    return fit_path


def test_fit_completes_n_trials_and_best_beats_initial(finished_fit, capsys):
    assert main(["best", str(finished_fit)]) == 0
    best_loss = float(re.search(r"loss\s+(\S+)", capsys.readouterr().out).group(1))
    assert best_loss < INITIAL_LOSS
    trial_dirs = sorted((finished_fit.parent / "trials").glob("trial-*"))
    assert len(trial_dirs) == 6


def test_first_trial_uses_initial_values(finished_fit):
    manifest = json.loads((finished_fit.parent / "trials" / "trial-0001" / "manifest.json").read_text())
    assert manifest["params"] == INITIAL
    rendered = yaml.safe_load((finished_fit.parent / "trials" / "trial-0001" / "config" / "model.yaml").read_text())
    assert rendered == INITIAL


def test_each_trial_dir_is_self_describing(finished_fit):
    for trial_dir in sorted((finished_fit.parent / "trials").glob("trial-*")):
        assert (trial_dir / "config" / "model.yaml").is_file()
        assert (trial_dir / "job.out").is_file() and (trial_dir / "job.err").is_file()
        assert json.loads((trial_dir / "exit_codes.json").read_text()) == {"run": 0, "evaluate": 0}
        manifest = json.loads((trial_dir / "manifest.json").read_text())
        assert {"params", "seed", "config_hash", "evaluator_id"} <= set(manifest)
        assert manifest["seed"] == 7
        job_script = (trial_dir / "job.sh").read_text()
        assert "model.py" in job_script and "evaluate.py" in job_script


def test_trial_rows_move_rendered_submitted_complete_with_scores(finished_fit):
    with TrialStore(finished_fit.parent / "trials") as store:
        trials = store.trials()
        assert [trial.state for trial in trials] == ["complete"] * 6
        assert all(trial.rendered_at <= trial.submitted_at <= trial.ended_at for trial in trials)
        assert all(trial.job_name == f"jf-toy-{trial.trial_number}" for trial in trials)
        assert all(trial.model_version == "toy-model 1.2" for trial in trials)
        assert store.best(json.loads((finished_fit.parent / "trials" / "trial-0001" / "manifest.json").read_text())["evaluator_id"])


def test_study_journal_matches_trial_database(finished_fit):
    trial_root = finished_fit.parent / "trials"
    journal = str(trial_root / "study.journal")
    study = optuna.load_study(study_name="toy", storage=JournalStorage(JournalFileBackend(journal)))
    with TrialStore(trial_root) as store:
        database_trials = store.trials()
    assert len(study.trials) == len(database_trials)
    for database_trial in database_trials:
        optuna_trial = study.trials[database_trial.optuna_trial_number]
        assert optuna_trial.state is optuna.trial.TrialState.COMPLETE
        assert optuna_trial.params == database_trial.params


def test_best_prints_trial_loss_and_params(finished_fit, capsys):
    assert main(["best", str(finished_fit)]) == 0
    output = capsys.readouterr().out
    assert re.search(r"trial \d+\s+loss \S+", output)
    assert re.search(r"x = \S+", output) and re.search(r"k = \d+", output)



def test_unknown_sampler_is_refused(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path)
    fit = yaml.safe_load(fit_path.read_text())
    fit["minimiser"]["sampler"] = "NoSuchSampler"
    fit_path.write_text(yaml.safe_dump(fit))
    assert main(["fit", str(fit_path)]) == 1
    assert "no Optuna sampler called 'NoSuchSampler'" in capsys.readouterr().err
    assert not list((tmp_path / "trials").glob("trial-*"))


def test_stray_trial_dir_stops_fit_cleanly_and_is_kept(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path, n_trials=4)
    stray = tmp_path / "trials" / "trial-0003"
    stray.mkdir(parents=True)
    (stray / "mine.txt").write_text("user file")
    assert main(["fit", str(fit_path)]) == 1
    error = capsys.readouterr().err
    assert "trial-0003" in error and "already exists" in error and "next fit removes" in error
    assert (stray / "mine.txt").read_text() == "user file"
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.trial_number for trial in store.trials()] == [1, 2]
    (stray / "mine.txt").unlink()
    stray.rmdir()
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        assert [trial.trial_number for trial in store.trials()] == [1, 2, 3, 4]


TRIAL_3_WAITS_FOR_TRIAL_2 = """\
import json, pathlib, sys, time
output_path = pathlib.Path(sys.argv[2])
status_path = output_path.parents[1] / "status.json"
deadline = time.monotonic() + 30
while output_path.parent.name == "trial-0003" and time.monotonic() < deadline:
    try:
        trials = json.loads(status_path.read_text())["trials"]
    except (FileNotFoundError, json.JSONDecodeError):
        trials = []
    if any(trial["trial_number"] == 2 and trial["state"] == "complete" for trial in trials):
        break
    time.sleep(0.01)
"""


def test_stray_trial_dir_drains_running_trials(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path, n_trials=4)
    # Trials 2 and 3 start together; unless Trial 3 outlasts Trial 2's collection, both can end in one poll
    # and nothing is left to drain. The status snapshot is rewritten only after a whole poll pass.
    (tmp_path / "model.py").write_text(TRIAL_3_WAITS_FOR_TRIAL_2 + MODEL_SCRIPT)
    fit = yaml.safe_load(fit_path.read_text())
    fit["execution"]["max_concurrent"] = 2
    fit_path.write_text(yaml.safe_dump(fit))
    (tmp_path / "trials" / "trial-0004").mkdir(parents=True)
    assert main(["fit", str(fit_path)]) == 1
    captured = capsys.readouterr()
    assert "trial-0004" in captured.err and "draining" in captured.out
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert [trial.trial_number for trial in trials] == [1, 2, 3]
    assert all(trial.state in FINAL_STATES for trial in trials)
