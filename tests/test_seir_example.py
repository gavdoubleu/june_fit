"""Fake SEIR example: slow recovery test, the v1 acceptance test. Run with `pytest -m slow`."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

EXAMPLE_DIR = Path(__file__).resolve().parents[1] / "examples" / "seir"
DATA_DIR = EXAMPLE_DIR / "data"


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def set_fit_options(fit_path: Path, n_trials: int) -> None:
    fit = yaml.safe_load(fit_path.read_text())
    fit["minimiser"]["n_trials"] = n_trials
    fit["execution"]["poll_interval"] = 0.05
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))


def june_fit(*arguments: str, timeout: float = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "june_fit.cli", *arguments], capture_output=True, text=True, timeout=timeout
    )


def copy_example(destination: Path, initial: dict | None = None, n_trials: int = 40) -> Path:
    """examples/seir copied to destination, with fit options set and, if given, new initial values."""
    shutil.copytree(EXAMPLE_DIR, destination, ignore=shutil.ignore_patterns("trials*", "__pycache__"))
    fit_path = destination / "fit.yaml"
    set_fit_options(fit_path, n_trials=n_trials)
    if initial is not None:
        fit = yaml.safe_load(fit_path.read_text())
        for name, value in initial.items():
            fit["params"][name]["initial"] = value
        fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


def fit_and_read_best(fit_path: Path) -> dict:
    fitted = june_fit("fit", str(fit_path), timeout=1800)
    assert fitted.returncode == 0, fitted.stdout + fitted.stderr
    best = june_fit("best", str(fit_path), "--json")
    assert best.returncode == 0, best.stdout + best.stderr
    return json.loads(best.stdout)["best"]


@pytest.mark.slow
def test_loss_at_truth_is_below_loss_at_initial(tmp_path):
    truth_parameters = json.loads((DATA_DIR / "truth.json").read_text())["parameters"]

    truth_loss = fit_and_read_best(copy_example(tmp_path / "truth", initial=truth_parameters, n_trials=1))["loss"]
    initial_loss = fit_and_read_best(copy_example(tmp_path / "initial", n_trials=1))["loss"]

    assert truth_loss < initial_loss


@pytest.mark.slow
def test_forty_trial_fit_recovers_truth_parameters(tmp_path):
    truth_parameters = json.loads((DATA_DIR / "truth.json").read_text())["parameters"]
    repo_before = tree_digest(EXAMPLE_DIR)

    best_params = fit_and_read_best(copy_example(tmp_path / "seir"))["params"]

    assert abs(best_params["beta"] / truth_parameters["beta"] - 1) <= 0.05, best_params
    assert abs(best_params["ignition_offset"] - truth_parameters["ignition_offset"]) <= 1, best_params
    assert tree_digest(EXAMPLE_DIR) == repo_before


def test_slurm_example_validates_and_fits_the_same_problem_as_the_local_one(tmp_path):
    from june_fit import fit_spec

    shutil.copytree(EXAMPLE_DIR, tmp_path / "seir", ignore=shutil.ignore_patterns("trials*", "__pycache__"))
    validated = june_fit("validate", str(tmp_path / "seir" / "fit_slurm.yaml"))
    assert validated.returncode == 0, validated.stdout + validated.stderr
    assert "sbatch flags: -p cpu -q debug -t 00:10:00 -n 1 --mem 1G" in validated.stdout
    local = fit_spec.load(tmp_path / "seir" / "fit.yaml")
    slurm = fit_spec.load(tmp_path / "seir" / "fit_slurm.yaml")
    assert slurm.spec_hash() == local.spec_hash()
    assert slurm.minimiser == local.minimiser and slurm.evaluate == local.evaluate
