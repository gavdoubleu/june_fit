"""Real-cluster acceptance on NCC (Phase 11). Submits real jobs: run with `pytest -m slurm` on a login node.

A 6-Trial SEIR fit through SlurmBackend, configured by examples/seir/fit_slurm.yaml (partition cpu, qos debug,
1 task, 1G, 10 minutes, 3 at once). The
fitter is killed once jobs are recorded, then restarted: it must adopt them, finish, and leave exactly one job per
Trial in sacct. Then a rescore runs through its rescore_execution (5 minutes).

The fit dir must be on a filesystem the compute nodes see, so it goes under JUNE_FIT_SLURM_DIR (default
~/.cache/june_fit_slurm_tests), not pytest's tmp_path. It is removed when the test passes and kept when it fails.
"""

import getpass
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import pytest
import yaml

from test_seir_example import EXAMPLE_DIR

pytestmark = [
    pytest.mark.slurm,
    pytest.mark.skipif(shutil.which("sbatch") is None, reason="needs a SLURM login node"),
]

N_TRIALS = 6
QUEUE_TIMEOUT = 1800


def environment() -> dict:
    """This interpreter's bin dir first on PATH, so `python` in the jobs (sbatch exports PATH) has june_fit."""
    env = dict(os.environ)
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env['PATH']}"
    return env


def june_fit(*arguments: str, timeout: float = QUEUE_TIMEOUT) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "june_fit.cli", *arguments],
        capture_output=True, text=True, timeout=timeout, env=environment(),
    )


@pytest.fixture
def shared_dir():
    base = Path(os.environ.get("JUNE_FIT_SLURM_DIR", Path.home() / ".cache" / "june_fit_slurm_tests"))
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="ncc-", dir=base))


def write_slurm_example(root: Path) -> Path:
    """examples/seir copied to root; its fit_slurm.yaml as shipped, apart from n_trials and poll_interval."""
    shutil.copytree(EXAMPLE_DIR, root, ignore=shutil.ignore_patterns("trials*", "__pycache__"))
    fit_path = root / "fit_slurm.yaml"
    fit = yaml.safe_load(fit_path.read_text())
    fit["minimiser"]["n_trials"] = N_TRIALS
    fit["execution"]["poll_interval"] = 5
    fit["rescore_execution"]["poll_interval"] = 5
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


def recorded_job_ids(trial_root: Path) -> set[str]:
    return {path.stem for path in (trial_root / "slurm_jobs").glob("*.json")}


def wait_for_recorded_jobs(trial_root: Path, fitter: subprocess.Popen, count: int) -> None:
    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if len(recorded_job_ids(trial_root)) >= count:
            return
        if fitter.poll() is not None:
            raise AssertionError(f"fitter exited {fitter.returncode} before submitting: {fitter.communicate()}")
        time.sleep(1)
    raise TimeoutError(f"fewer than {count} jobs recorded")


def jobs_of_this_fit(since: str, name_prefix: str) -> Counter:
    """Job name -> how many jobs of that name sacct lists for this user since the test started."""
    listing = subprocess.run(
        ["sacct", "-X", "-n", "-P", "-u", getpass.getuser(), "-S", since, "-o", "JobName%200"],
        capture_output=True, text=True, check=True,
    ).stdout
    return Counter(name for name in listing.split() if name.startswith(name_prefix))


def test_seir_fit_on_ncc_survives_a_killed_fitter_and_rescores(shared_dir):
    since = time.strftime("%Y-%m-%dT%H:%M:%S")
    root = shared_dir / "seir"
    fit_path = write_slurm_example(root)
    trial_root = root / "trials_slurm"

    validated = june_fit("validate", str(fit_path), timeout=120)
    assert validated.returncode == 0, validated.stdout + validated.stderr
    assert "sbatch flags: -p cpu -q debug -t 00:10:00 -n 1 --mem 1G" in validated.stdout

    fitter = subprocess.Popen(
        [sys.executable, "-m", "june_fit.cli", "fit", str(fit_path)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=environment(),
    )
    try:
        wait_for_recorded_jobs(trial_root, fitter, count=2)
    finally:
        fitter.send_signal(signal.SIGKILL)
        fitter.communicate()
    adopted = recorded_job_ids(trial_root)

    resumed = june_fit("fit", str(fit_path))
    assert resumed.returncode == 0, resumed.stdout + resumed.stderr

    best = json.loads(june_fit("best", str(fit_path), "--json", timeout=120).stdout)
    assert best["best"] is not None and best["unscored"] == []
    trial_dirs = sorted(trial_root.glob("trial-*"))
    assert len(trial_dirs) == N_TRIALS
    for trial_dir in trial_dirs:
        assert (trial_dir / "job.out").exists() and (trial_dir / "job.err").exists(), trial_dir
        assert (trial_dir / "result.json").exists(), trial_dir

    assert adopted <= recorded_job_ids(trial_root), "jobs submitted before the kill were adopted, not lost"
    some_job_name = next((trial_root / "slurm_jobs" / "by_name").glob("*.json")).stem
    name_prefix = some_job_name.rsplit("-", 1)[0] + "-"  # jf-<name>-<fit token>-
    fit_jobs = jobs_of_this_fit(since, name_prefix)
    assert sorted(fit_jobs.values()) == [1] * N_TRIALS, f"one SLURM job per Trial: {fit_jobs}"

    with (root / "evaluate.py").open("a") as script:
        script.write("\n# changed for the acceptance test: a new evaluator id, so every Trial is rescored\n")

    rescored = june_fit("rescore", str(fit_path))
    assert rescored.returncode == 0, rescored.stdout + rescored.stderr
    assert f"rescored {N_TRIALS} Trial(s)" in rescored.stdout
    assert "rescore sbatch flags: -p cpu -q debug -t 00:05:00 -n 1 --mem 1G" in rescored.stdout
    rescore_jobs = [name for name in jobs_of_this_fit(since, name_prefix) if "-rescore-" in name]
    assert len(rescore_jobs) == N_TRIALS

    shutil.rmtree(shared_dir)
