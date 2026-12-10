"""Disk-full detection end to end, on local and on fake SLURM: the fit stops, drains and resume retries the Trial."""

from pathlib import Path

import pytest
import yaml

from june_fit.cli import main
from june_fit.trial_store import TrialStore
from test_fit import write_model_fit
from test_slurm_backend import BACKENDS, on_backend, outcomes

DISK_FULL_MODEL_SCRIPT = """\
import json, sys, yaml
if sys.argv[3] in open("disk_full_trials.txt").read().split():
    sys.stdout.write("progress\\n" * 300_000)  # a large log, the message near its end
    sys.stderr.write("OSError: [Errno 28] No space left on device: 'output.h5'\\n")
    sys.stdout.write("shutting down\\n" * 100)
    sys.exit(1)
config = yaml.safe_load(open(sys.argv[1]))
json.dump({"x": config["x"], "k": config["k"]}, open(sys.argv[2], "w"))
"""


def write_disk_full_fit(root: Path, disk_full_trials: list[str], n_trials: int, **execution) -> Path:
    """The toy fit, but its model fills the disk for the named trial ids."""
    fit_path = write_model_fit(root, n_trials)
    (root / "model.py").write_text(DISK_FULL_MODEL_SCRIPT)
    (root / "disk_full_trials.txt").write_text("\n".join(disk_full_trials) + "\n")
    fit = yaml.safe_load(fit_path.read_text())
    fit["run"] += " {trial_id}"
    fit["execution"].update(execution)
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


@pytest.mark.parametrize("backend", BACKENDS)
def test_disk_full_drains_exits_1_and_resume_retries_the_trial(tmp_path, monkeypatch, capsys, backend):
    # Trial 1 runs alone; then Trials 2 and 3 run together and Trial 2 fills the disk.
    fit_path = write_disk_full_fit(tmp_path / "fit", ["trial-0002"], n_trials=3, max_concurrent=2)
    on_backend(fit_path, backend, monkeypatch)
    trial_root = tmp_path / "fit" / "trials"

    assert main(["fit", str(fit_path)]) == 1
    err = capsys.readouterr().err
    assert "disk full: free space under trial_root" in err and str(trial_root) in err
    trials = outcomes(trial_root)
    assert [trial[1] for trial in trials] == ["complete", "failed", "complete"], "Trial 3 was drained"
    full = trials[1]
    assert full[3] == "infrastructure"
    assert all(trial[4] is None for trial in trials), "no retry in the same fit"

    (tmp_path / "fit" / "disk_full_trials.txt").write_text("")  # space freed
    assert main(["fit", str(fit_path)]) == 0
    trials = outcomes(trial_root)
    retry = trials[3]
    assert retry[1] == "complete" and retry[4] is not None and retry[2] == full[2]


def test_disk_full_is_recorded_with_reason_disk_full(tmp_path):
    fit_path = write_disk_full_fit(tmp_path / "fit", ["trial-0002"], n_trials=2)
    assert main(["fit", str(fit_path)]) == 1
    with TrialStore(tmp_path / "fit" / "trials") as store:
        failed = store.trials()[1]
    assert (failed.failure_class, failed.failure_reason) == ("infrastructure", "disk full")
