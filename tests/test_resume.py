"""Resume of `june-fit fit`: lockfile, spec hash, Ctrl-C detach and restart reconciliation."""

import os
import socket

import json
import shutil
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

from june_fit import fit_loop, minimiser, trial_store
from june_fit.backends import JobState, LocalBackend
from june_fit.cli import main
from june_fit.trial_store import TrialStore
from test_fit import INITIAL, write_model_fit
from test_fit_concurrency import write_timed_fit
from test_fit_failures import use_flaky_backend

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


def test_unchanged_spec_resumes_and_stamps_one_spec_hash_on_every_trial(tmp_path):
    fit_path = write_model_fit(tmp_path, n_trials=1)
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
import json, sys, time, yaml
open("runs.log", "a").write(sys.argv[3] + "\\n")
sleeps = json.load(open("sleeps.json"))
time.sleep(sleeps.get(sys.argv[3], sleeps["default"]))
config = yaml.safe_load(open(sys.argv[1]))
json.dump({"x": config["x"], "k": config["k"]}, open(sys.argv[2], "w"))
"""


def write_logging_fit(root: Path, n_trials: int, sleeps: dict | None = None) -> Path:
    """The toy fit with 3 slots; its model sleeps per trial id and logs each run to runs.log."""
    fit_path = write_timed_fit(root, sleeps or {"default": 0.2}, n_trials)
    (root / "model.py").write_text(LOGGING_MODEL_SCRIPT)
    return fit_path


class SimulatedCrash(BaseException):
    """Stands in for the fitter dying at a chosen point."""


def crash_once(monkeypatch, owner, method_name: str, on_call: int = 1) -> None:
    """Make owner.method_name raise SimulatedCrash on its on_call-th call, then behave normally."""
    original = getattr(owner, method_name)
    calls = Counter()

    def crashing(*arguments, **keywords):
        calls["n"] += 1
        if calls["n"] == on_call:
            raise SimulatedCrash(method_name)
        return original(*arguments, **keywords)

    monkeypatch.setattr(owner, method_name, crashing)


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


def crash_then_resume(monkeypatch, fit_path: Path, while_down=lambda: None) -> None:
    with pytest.raises(SimulatedCrash):
        main(["fit", str(fit_path)])
    monkeypatch.undo()
    while_down()
    assert main(["fit", str(fit_path)]) == 0


def test_database_final_but_optuna_running_replays_the_tell(tmp_path, monkeypatch):
    fit_path = write_logging_fit(tmp_path, n_trials=4)
    crash_once(monkeypatch, minimiser.Minimiser, "tell", on_call=2)
    crash_then_resume(monkeypatch, fit_path)
    assert_resumed_cleanly(tmp_path, 4)


CRASH_POINTS = {
    "optuna running without database row": (trial_store.TrialStore, "add_rendered", 2),
    "rendered, never submitted": (LocalBackend, "submit", 2),
    "rendered, submitted but job id not recorded": (trial_store.TrialStore, "mark_submitted", 2),
    "submitted": (LocalBackend, "poll", 2),
}


@pytest.mark.parametrize("crash_point", CRASH_POINTS, ids=list(CRASH_POINTS))
def test_restart_after_crash_loses_and_duplicates_nothing(tmp_path, monkeypatch, crash_point):
    fit_path = write_logging_fit(tmp_path, n_trials=5)
    crash_once(monkeypatch, *CRASH_POINTS[crash_point])
    crash_then_resume(monkeypatch, fit_path)
    assert_resumed_cleanly(tmp_path, 5)


FIRST_TRIAL_CRASH_POINTS = {
    "asked, never recorded": (trial_store.TrialStore, "add_rendered", 1),
    "enqueued, never asked": (optuna.study.Study, "ask", 1),
}


@pytest.mark.parametrize("crash_point", FIRST_TRIAL_CRASH_POINTS, ids=list(FIRST_TRIAL_CRASH_POINTS))
def test_crash_before_trial_1_is_recorded_still_runs_initial_values_first(tmp_path, monkeypatch, crash_point):
    fit_path = write_logging_fit(tmp_path, n_trials=4)
    crash_once(monkeypatch, *FIRST_TRIAL_CRASH_POINTS[crash_point])
    crash_then_resume(monkeypatch, fit_path)
    assert_resumed_cleanly(tmp_path, 4)
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert trials[0].params == INITIAL
    assert all(trial.params != INITIAL for trial in trials[1:]), "a stale enqueue is not asked again"


def test_crash_between_retry_enqueue_and_ask_does_not_run_its_params_twice(tmp_path, monkeypatch):
    fit_path = write_logging_fit(tmp_path, n_trials=3, sleeps={"default": 0.1})
    edit_fit(fit_path, lambda fit: fit["execution"].update(max_concurrent=1))
    use_flaky_backend(monkeypatch, {"jf-toy-2": JobState.INFRA_FAILED})
    crash_once(monkeypatch, optuna.study.Study, "ask", on_call=3)  # trial 2's retry: enqueued, not asked
    with pytest.raises(SimulatedCrash):
        main(["fit", str(fit_path)])
    monkeypatch.undo()
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert [(trial.state, trial.retry_of) for trial in trials] == [
        ("complete", None),
        ("failed", None),
        ("complete", trials[1].id),
        ("complete", None),
    ]
    journal = str(tmp_path / "trials" / "study.journal")
    study = optuna.load_study(study_name="toy", storage=JournalStorage(JournalFileBackend(journal)))
    fresh_trial = study.trials[trials[3].optuna_trial_number]
    assert "fixed_params" not in fresh_trial.system_attrs, "the stale enqueue is not asked as a fresh Trial"


def test_resumed_fit_does_not_replay_the_samples_of_its_first_start(tmp_path):
    fit_path = write_model_fit(tmp_path, n_trials=2)
    assert main(["fit", str(fit_path)]) == 0
    edit_fit(fit_path, lambda fit: fit["minimiser"].update(n_trials=3))
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert trials[2].params != trials[1].params, "first random sample after resume is a fresh draw"


def test_submitted_job_that_finished_while_down_is_collected(tmp_path, monkeypatch):
    fit_path = write_logging_fit(tmp_path, n_trials=3, sleeps={"default": 0.1})
    crash_once(monkeypatch, LocalBackend, "poll", on_call=1)
    crash_then_resume(monkeypatch, fit_path, while_down=lambda: time.sleep(1.0))
    assert_resumed_cleanly(tmp_path, 3)


def test_job_the_backend_forgot_is_decided_from_its_result(tmp_path, monkeypatch):
    fit_path = write_logging_fit(tmp_path, n_trials=3, sleeps={"default": 0.1})
    crash_once(monkeypatch, LocalBackend, "poll", on_call=1)

    def forget_jobs():
        time.sleep(1.0)
        shutil.rmtree(tmp_path / "trials" / "local_jobs")

    crash_then_resume(monkeypatch, fit_path, while_down=forget_jobs)
    assert_resumed_cleanly(tmp_path, 3)


def test_retry_pending_at_crash_is_run_after_restart(tmp_path, monkeypatch):
    fit_path = write_logging_fit(tmp_path, n_trials=2, sleeps={"default": 0.1})
    edit_fit(fit_path, lambda fit: fit["execution"].update(max_concurrent=1))
    use_flaky_backend(monkeypatch, {"jf-toy-2": JobState.INFRA_FAILED})
    crash_once(monkeypatch, minimiser.Minimiser, "tell", on_call=2)  # trial 2's FAIL, before its retry is queued
    with pytest.raises(SimulatedCrash):
        main(["fit", str(fit_path)])
    monkeypatch.undo()
    assert main(["fit", str(fit_path)]) == 0
    with TrialStore(tmp_path / "trials") as store:
        trials = store.trials()
    assert [(trial.state, trial.retry_of) for trial in trials] == [
        ("complete", None),
        ("failed", None),
        ("complete", trials[1].id),
    ]
    assert trials[2].params == trials[1].params


def start_fitter(fit_path: Path) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "june_fit.cli", "fit", str(fit_path)],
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


def started_but_unfinished(root: Path) -> list[str]:
    started = (root / "runs.log").read_text().split()
    return [trial_id for trial_id in started if not (root / "trials" / trial_id / "result.json").exists()]


def test_ctrl_c_detaches_leaving_jobs_running_and_restart_collects_them(tmp_path):
    fit_path = write_logging_fit(tmp_path, n_trials=5, sleeps={"trial-0001": 0.1, "default": 1.5})
    fitter = start_fitter(fit_path)
    wait_for_runs(tmp_path, 3)
    fitter.send_signal(signal.SIGINT)
    _, error = fitter.communicate(timeout=20)
    assert fitter.returncode == 130
    assert "detached" in error and "left running" in error
    left_running = started_but_unfinished(tmp_path)
    assert left_running, "Ctrl-C does not cancel jobs"
    assert not (tmp_path / "trials" / "fit.lock").exists(), "a detached fitter releases its lock"
    time.sleep(2.0)
    assert all((tmp_path / "trials" / trial_id / "result.json").exists() for trial_id in left_running)
    assert main(["fit", str(fit_path)]) == 0
    assert_resumed_cleanly(tmp_path, 5)


def test_killed_fitter_restarts_without_losing_or_duplicating_trials(tmp_path, capsys):
    fit_path = write_logging_fit(tmp_path, n_trials=6, sleeps={"trial-0001": 0.1, "default": 0.8})
    fitter = start_fitter(fit_path)
    wait_for_runs(tmp_path, 3)
    fitter.kill()
    fitter.communicate(timeout=20)
    assert started_but_unfinished(tmp_path), "jobs outlive the fitter"
    assert main(["fit", str(fit_path)]) == 0
    assert "stale lock" in capsys.readouterr().out
    assert_resumed_cleanly(tmp_path, 6)


def ctrl_c_after(monkeypatch, method_name: str, on_call: int = 1) -> None:
    """Deliver SIGINT to this process just as FitLoop.method_name returns from its on_call-th call."""
    original = getattr(fit_loop.FitLoop, method_name)
    calls = Counter()

    def then_interrupt(self, *arguments, **keywords):
        result = original(self, *arguments, **keywords)
        calls["n"] += 1
        if calls["n"] == on_call:
            signal.raise_signal(signal.SIGINT)
        return result

    monkeypatch.setattr(fit_loop.FitLoop, method_name, then_interrupt)


@pytest.mark.parametrize(
    ("method_name", "on_call", "expected"),
    [
        ("reconcile", 1, 0),  # before Trial 1
        ("handle_end", 1, 1),  # while Trial 1 is told, with 3 slots about to open
        ("start_trial", 2, 2),  # while filling the 3 slots
    ],
)
def test_no_trial_is_submitted_after_ctrl_c(tmp_path, monkeypatch, capsys, method_name, on_call, expected):
    fit_path = write_logging_fit(tmp_path, n_trials=5, sleeps={"default": 0.1})
    ctrl_c_after(monkeypatch, method_name, on_call)
    asked = Counter()
    original_ask = minimiser.Minimiser.ask

    def counting_ask(self, *arguments, **keywords):
        asked["n"] += 1
        return original_ask(self, *arguments, **keywords)

    monkeypatch.setattr(minimiser.Minimiser, "ask", counting_ask)
    assert main(["fit", str(fit_path)]) == 130
    assert asked["n"] == expected, "nothing is asked after Ctrl-C"
    with TrialStore(tmp_path / "trials") as store:
        assert len(store.trials()) == expected, "nothing is submitted after Ctrl-C"


def test_ctrl_c_after_first_trial_failed_reports_the_failure(tmp_path, monkeypatch):
    fit_path = write_logging_fit(tmp_path, n_trials=5, sleeps={"default": 0.1})
    (tmp_path / "model.py").write_text("import sys\nsys.exit('model crashed')\n")
    ctrl_c_after(monkeypatch, "handle_end")
    assert main(["fit", str(fit_path)]) == 1, "a fatal failure is not hidden as a detach"
