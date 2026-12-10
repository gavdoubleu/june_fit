"""End-to-end scheduling of `june-fit fit`: concurrent slots, budgets and drain."""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml

from june_fit.cli import main
from june_fit.trial_store import TrialStore
from test_fit import write_model_fit
from test_slurm_backend import BACKENDS, on_backend

TIMED_MODEL_SCRIPT = """\
import json, sys, time, yaml
started = time.time()
sleeps = json.load(open("sleeps.json"))
sleep = sleeps.get(sys.argv[3], sleeps["default"])
if sleep == "crash":
    sys.exit("model crashed")
time.sleep(sleep)
config = yaml.safe_load(open(sys.argv[1]))
json.dump({"x": config["x"], "k": config["k"], "started": started, "ended": time.time()}, open(sys.argv[2], "w"))
"""


def write_timed_fit(root: Path, sleeps: dict, n_trials: int, circuit_breaker: int = 3, **minimiser_fields) -> Path:
    """The toy fit, but its model sleeps per trial id (default under "default"), or crashes for "crash",
    and records when it ran."""
    fit_path = write_model_fit(root, n_trials)
    (root / "model.py").write_text(TIMED_MODEL_SCRIPT)
    (root / "sleeps.json").write_text(json.dumps(sleeps))
    fit = yaml.safe_load(fit_path.read_text())
    fit["run"] += " {trial_id}"
    fit["execution"]["max_concurrent"] = 3
    fit["circuit_breaker"] = circuit_breaker
    fit["minimiser"].update(minimiser_fields)
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))
    return fit_path


def run_intervals(trial_root: Path) -> dict[int, tuple[float, float]]:
    """Trial number → (started, ended) of its model run."""
    intervals = {}
    for trial_dir in sorted(trial_root.glob("trial-*")):
        output = json.loads((trial_dir / "output.json").read_text())
        intervals[int(trial_dir.name.split("-")[1])] = (output["started"], output["ended"])
    return intervals


def most_running_at_once(intervals: dict[int, tuple[float, float]]) -> int:
    return max(
        sum(started <= moment < ended for started, ended in intervals.values())
        for moment, _ in intervals.values()
    )


def test_slots_are_refilled_out_of_order_up_to_max_concurrent(tmp_path):
    fit_path = write_timed_fit(tmp_path, {"trial-0002": 1.5, "default": 0.3}, n_trials=7)
    assert main(["fit", str(fit_path)]) == 0
    intervals = run_intervals(tmp_path / "trials")
    assert sorted(intervals) == list(range(1, 8))
    assert most_running_at_once(intervals) == 3
    assert all(started >= intervals[1][1] for started, _ in list(intervals.values())[1:]), "Trial 1 runs alone"
    assert intervals[5][0] < intervals[2][1], "slots freed by later Trials are refilled while Trial 2 runs"


@pytest.mark.parametrize("backend", BACKENDS)
def test_breaker_trip_drains_running_trials_then_exits_non_zero(tmp_path, capsys, monkeypatch, backend):
    sleeps = {"trial-0002": "crash", "trial-0003": "crash", "default": 1.0}
    fit_path = write_timed_fit(tmp_path, sleeps | {"trial-0001": 0.1}, n_trials=10, circuit_breaker=2)
    on_backend(fit_path, backend, monkeypatch)
    assert main(["fit", str(fit_path)]) == 1
    captured = capsys.readouterr()
    assert "circuit breaker tripped after 2 failures in a row" in captured.err
    assert re.search(r"stopped submitting; draining [12] running Trial\(s\)", captured.out)
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert [trial.state for trial in trials[:3]] == ["complete", "failed", "failed"]
    drained = trials[3:]
    assert drained and all(trial.state == "complete" for trial in drained), "running Trials finish, not cancelled"
    tripped_at = max(trials[1].ended_at, trials[2].ended_at)  # the second crash trips it, in either order
    assert all(trial.submitted_at <= tripped_at for trial in trials), "nothing submitted after the trip"


def test_max_hours_stops_submission_and_drains_then_exits_zero(tmp_path, capsys):
    # Trial 1 runs alone for ~1 s, then Trials 2-4 fill the slots and run for ~1 s more. The deadline
    # falls mid-way through that second wave, when no slot frees, so no submit decision is near it.
    max_seconds = 1.6
    fit_path = write_timed_fit(tmp_path, {"default": 1.0}, n_trials=50, max_hours=max_seconds / 3600)
    assert main(["fit", str(fit_path)]) == 0
    assert "max_hours reached" in capsys.readouterr().out
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert len(trials) == 4, "Trial 1, then one full wave of max_concurrent"
    assert all(trial.state == "complete" for trial in trials), "running Trials are drained, not cancelled"
    # max_hours counts from this fitter's start, which its status snapshot records.
    fitter = json.loads((tmp_path / "trials" / "status.json").read_text())["fitter"]
    deadline = datetime.fromisoformat(fitter["started_at"]) + timedelta(seconds=max_seconds)
    assert all(datetime.fromisoformat(trial.submitted_at) <= deadline for trial in trials)
    assert all(datetime.fromisoformat(trial.ended_at) > deadline for trial in trials[1:]), "the wave is drained"
