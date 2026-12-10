"""Resume of `june-fit fit`: lockfile, spec hash, Ctrl-C detach and restart reconciliation."""

import os
import socket

import signal
import subprocess
import threading
import sys
import time
from collections import Counter
from pathlib import Path

import optuna
import pytest
import yaml
from optuna.storages.journal import JournalFileBackend, JournalStorage

from june_fit import trial_store
from june_fit.cli import main
from june_fit.trial_lifecycle.lifecycle import TrialLifecycle
from june_fit.trial_store import TrialStore
from test_fit import write_model_fit
from test_fit_concurrency import write_timed_fit
from test_slurm_backend import BACKENDS, on_backend

HOST = socket.gethostname()


def test_second_fit_while_one_runs_exits_non_zero_naming_host_and_pid(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path)
    (tmp_path / "trials").mkdir()
    (tmp_path / "trials" / "fit.lock").write_text(f"{HOST}:{os.getpid()}\n")
    assert main(["fit", str(fit_path)]) == 1
    assert f"{HOST}:{os.getpid()}" in capsys.readouterr().err
    assert not list((tmp_path / "trials").glob("trial-*"))


def dead_pid() -> int:
    """A pid no process has: a child that has exited and been reaped."""
    pid = os.fork()
    if pid == 0:
        os._exit(0)
    os.waitpid(pid, 0)
    return pid


def test_stale_lock_on_this_host_is_reported_and_taken_over(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path, n_trials=1)
    (tmp_path / "trials").mkdir()
    stale_owner = f"{HOST}:{dead_pid()}"
    (tmp_path / "trials" / "fit.lock").write_text(stale_owner + "\n")
    assert main(["fit", str(fit_path)]) == 0
    assert f"stale lock {stale_owner}" in capsys.readouterr().out
    assert not (tmp_path / "trials" / "fit.lock").exists(), "lock released when the fit ends"


def test_two_fitters_taking_over_one_stale_lock_never_both_hold_it(tmp_path):
    """B races in while A is mid-takeover, after both have seen the same stale holder."""
    lock_path = tmp_path / "fit.lock"
    lock_path.write_text(f"{HOST}:{dead_pid()}\n")
    second_fitter_outcome: list[BaseException | None] = []

    def acquire_second_fitter() -> None:
        second_fitter = trial_store.FitLock(tmp_path, report=lambda message: None)
        second_fitter.owner = f"{HOST}:{os.getppid()}"
        try:
            second_fitter.acquire()
            second_fitter_outcome.append(None)
        except trial_store.LockHeld as error:
            second_fitter_outcome.append(error)

    second_fitter_thread = threading.Thread(target=acquire_second_fitter)

    def start_second_fitter_mid_takeover(message: str) -> None:
        second_fitter_thread.start()
        second_fitter_thread.join(timeout=1.0)

    first_fitter = trial_store.FitLock(tmp_path, report=start_second_fitter_mid_takeover)
    first_fitter.acquire()
    second_fitter_thread.join()
    assert isinstance(second_fitter_outcome[0], trial_store.LockHeld), "the second fitter is refused"
    assert lock_path.read_text().strip() == first_fitter.owner


def test_lock_from_another_host_is_refused_with_its_path(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path)
    lock_path = tmp_path / "trials" / "fit.lock"
    lock_path.parent.mkdir()
    lock_path.write_text("other-node.example:12345\n")
    assert main(["fit", str(fit_path)]) == 1
    error = capsys.readouterr().err
    assert "other-node.example:12345" in error and str(lock_path) in error


def edit_fit(fit_path, change) -> None:
    fit = yaml.safe_load(fit_path.read_text())
    change(fit)
    fit_path.write_text(yaml.safe_dump(fit, sort_keys=False))


@pytest.mark.parametrize("backend", BACKENDS)
def test_unchanged_spec_resumes_and_stamps_one_spec_hash_on_every_trial(tmp_path, monkeypatch, backend):
    fit_path = write_model_fit(tmp_path, n_trials=1)
    on_backend(fit_path, backend, monkeypatch)
    assert main(["fit", str(fit_path)]) == 0
    edit_fit(fit_path, lambda fit: fit["minimiser"].update(n_trials=2))
    edit_fit(fit_path, lambda fit: fit["params"]["x"].update(initial=0.5))
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert len(trials) == 2
    assert trials[0].spec_hash and trials[0].spec_hash == trials[1].spec_hash


SPEC_CHANGES = {
    "bounds": lambda root, fit: fit["params"]["x"].update(bounds=[0.0, 2.0]),
    "scale": lambda root, fit: fit["params"]["x"].update(bounds=[0.01, 1.0], scale="log"),
    "type": lambda root, fit: fit["params"]["k"].update(type="float"),
    "param name": lambda root, fit: fit["params"].update(y=fit["params"].pop("k")),
    "template": lambda root, fit: (root / "templates" / "model.yaml").write_text("x: {{ x }}\nk: {{ k + 1 }}\n"),
    "run command": lambda root, fit: fit.update(run=fit["run"] + " --verbose"),
    "seed": lambda root, fit: fit.update(seed=8),
    "run_vars": lambda root, fit: fit["run_vars"].update(extra="1"),
    "render_glob": lambda root, fit: fit.update(render_glob=["*.yaml", "*.yml"]),
}


@pytest.mark.parametrize("change", SPEC_CHANGES, ids=list(SPEC_CHANGES))
def test_changed_spec_refuses_resume(tmp_path, capsys, change):
    fit_path = write_model_fit(tmp_path, n_trials=1)
    assert main(["fit", str(fit_path)]) == 0
    if change == "render_glob":
        (tmp_path / "templates" / "extra.yml").write_text("a: 1\n")
    if change == "param name":
        (tmp_path / "templates" / "model.yaml").write_text("x: {{ x }}\nk: {{ y }}\n")
    edit_fit(fit_path, lambda fit: SPEC_CHANGES[change](tmp_path, fit))
    edit_fit(fit_path, lambda fit: fit["minimiser"].update(n_trials=2))
    capsys.readouterr()
    assert main(["fit", str(fit_path)]) == 1
    assert "spec hash" in capsys.readouterr().err
    assert len(list((tmp_path / "trials").glob("trial-*"))) == 1


LOGGING_MODEL_SCRIPT = """\
import json, os, sys, time, yaml
open("runs.log", "a").write(sys.argv[3] + "\\n")
sleeps = json.load(open("sleeps.json"))
sleep = sleeps.get(sys.argv[3], sleeps["default"])
if sleep == "hold":
    while not os.path.exists("release"):
        time.sleep(0.02)
else:
    time.sleep(sleep)
config = yaml.safe_load(open(sys.argv[1]))
json.dump({"x": config["x"], "k": config["k"]}, open(sys.argv[2], "w"))
"""


def write_logging_fit(root: Path, n_trials: int, sleeps: dict | None = None) -> Path:
    """The toy fit with 3 slots; its model sleeps per trial id and logs each run to runs.log.

    A sleep of "hold" makes the run wait until root/release exists, so it is still running however slowly
    the fitter or the machine goes.
    """
    fit_path = write_timed_fit(root, sleeps or {"default": 0.2}, n_trials)
    (root / "model.py").write_text(LOGGING_MODEL_SCRIPT)
    return fit_path


def assert_resumed_cleanly(root: Path, n_trials: int) -> None:
    """n_trials complete; every Trial's job ran exactly once; Study and database agree; nothing left running."""
    trial_root = root / "trials"
    with TrialStore(trial_root) as store:
        trials = store.trials()
    assert [trial.state for trial in trials] == ["complete"] * n_trials
    assert [trial.trial_number for trial in trials] == list(range(1, n_trials + 1))
    runs = Counter((root / "runs.log").read_text().split())
    assert runs == Counter(f"trial-{number:04d}" for number in range(1, n_trials + 1)), "no job lost or duplicated"
    journal = str(trial_root / "study.journal")
    study = optuna.load_study(study_name="toy", storage=JournalStorage(JournalFileBackend(journal)))
    assert not [trial for trial in study.trials if trial.state is optuna.trial.TrialState.RUNNING]
    database_numbers = {trial.optuna_trial_number for trial in trials}
    for optuna_trial in study.trials:
        if optuna_trial.number in database_numbers:
            assert optuna_trial.state is optuna.trial.TrialState.COMPLETE
        else:
            assert optuna_trial.state is optuna.trial.TrialState.FAIL, "an orphaned ask is told FAIL"
    assert not (trial_root / "fit.lock").exists()


def test_resumed_fit_does_not_replay_the_samples_of_its_first_start(tmp_path):
    fit_path = write_model_fit(tmp_path, n_trials=2)
    assert main(["fit", str(fit_path)]) == 0
    edit_fit(fit_path, lambda fit: fit["minimiser"].update(n_trials=3))
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert trials[2].params != trials[1].params, "first random sample after resume is a fresh draw"


def start_fitter(fit_path: Path, *options: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "june_fit.cli", "fit", str(fit_path), *options],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def wait_for_runs(root: Path, count: int, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if (root / "runs.log").exists() and len((root / "runs.log").read_text().split()) >= count:
            return
        time.sleep(0.05)
    raise TimeoutError(f"fewer than {count} runs started")


def wait_for_results(root: Path, trial_ids: list[str], timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if all((root / "trials" / trial_id / "result.json").exists() for trial_id in trial_ids):
            return
        time.sleep(0.05)
    raise TimeoutError(f"no result.json within {timeout} s for some of {trial_ids}")


def started_but_unfinished(root: Path) -> list[str]:
    started = (root / "runs.log").read_text().split()
    return [trial_id for trial_id in started if not (root / "trials" / trial_id / "result.json").exists()]


@pytest.mark.parametrize("backend", BACKENDS)
def test_ctrl_c_detaches_leaving_jobs_running_and_restart_collects_them(tmp_path, monkeypatch, backend):
    fit_path = write_logging_fit(tmp_path, n_trials=5, sleeps={"trial-0001": 0.1, "default": "hold"})
    fake_slurm = on_backend(fit_path, backend, monkeypatch)
    fitter = start_fitter(fit_path)
    try:
        wait_for_runs(tmp_path, 3)
        fitter.send_signal(signal.SIGINT)
        _, error = fitter.communicate(timeout=20)
        assert fitter.returncode == 130
        assert "detached" in error and "left running" in error
        left_running = started_but_unfinished(tmp_path)
        assert left_running, "Ctrl-C does not cancel jobs"
        if fake_slurm is not None:
            assert fake_slurm.calls("sbatch") and not fake_slurm.calls("scancel"), "SLURM jobs are left running"
        assert not (tmp_path / "trials" / "fit.lock").exists(), "a detached fitter releases its lock"
    finally:
        (tmp_path / "release").touch()  # held jobs never outlive the test
        if fitter.poll() is None:
            fitter.kill()
    wait_for_results(tmp_path, left_running)  # a cancelled job never writes one
    assert main(["fit", str(fit_path)]) == 0
    assert_resumed_cleanly(tmp_path, 5)


@pytest.mark.parametrize("backend", BACKENDS)
def test_killed_fitter_restarts_without_losing_or_duplicating_trials(tmp_path, capsys, monkeypatch, backend):
    fit_path = write_logging_fit(tmp_path, n_trials=6, sleeps={"trial-0001": 0.1, "default": 0.8})
    on_backend(fit_path, backend, monkeypatch)
    fitter = start_fitter(fit_path)
    wait_for_runs(tmp_path, 3)
    fitter.kill()
    fitter.communicate(timeout=20)
    assert started_but_unfinished(tmp_path), "jobs outlive the fitter"
    assert main(["fit", str(fit_path)]) == 0
    assert "stale lock" in capsys.readouterr().out
    assert_resumed_cleanly(tmp_path, 6)


def ctrl_c_after(monkeypatch, owner: type, method_name: str, on_call: int = 1) -> None:
    """Deliver SIGINT to this process just as owner.method_name returns from its on_call-th call.

    Calls returning None (a poll of a job still running) are not counted.
    """
    original = getattr(owner, method_name)
    calls = Counter()

    def then_interrupt(self, *arguments, **keywords):
        result = original(self, *arguments, **keywords)
        if result is not None:
            calls["n"] += 1
            if calls["n"] == on_call:
                signal.raise_signal(signal.SIGINT)
        return result

    monkeypatch.setattr(owner, method_name, then_interrupt)


@pytest.mark.parametrize("backend", BACKENDS)
def test_ctrl_c_after_first_trial_failed_reports_the_failure(tmp_path, monkeypatch, backend):
    fit_path = write_logging_fit(tmp_path, n_trials=5, sleeps={"default": 0.1})
    on_backend(fit_path, backend, monkeypatch)
    (tmp_path / "model.py").write_text("import sys\nsys.exit('model crashed')\n")
    ctrl_c_after(monkeypatch, TrialLifecycle, "poll_trial")
    assert main(["fit", str(fit_path)]) == 1, "a fatal failure is not hidden as a detach"
