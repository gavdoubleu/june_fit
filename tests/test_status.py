"""`june-fit status` and `best`: tables, --json, evaluator_id ranking and the live status snapshot."""

import json
import re

import pytest

from june_fit import fit_spec, fit_status
from june_fit.cli import main
from test_fit import write_model_fit
from test_fit_failures import write_crashing_fit
from test_resume import start_fitter, wait_for_runs, write_logging_fit

STATUS_KEYS = {
    "cleanup_failed",
    "fit_name",
    "source",
    "fit_running",
    "evaluator_id",
    "study_name",
    "counts",
    "running",
    "top",
    "unscored",
    "other_evaluators",
    "failure_streak",
    "budget",
}


def status_json(capsys, fit_path, *options) -> dict:
    return json.loads(run_ok(capsys, "status", fit_path, "--json", *options))


def run_ok(capsys, command, fit_path, *options) -> str:
    capsys.readouterr()
    assert main([command, str(fit_path), *options]) == 0
    return capsys.readouterr().out


def manifest_evaluator_id(fit_path, trial_number: int = 1) -> str:
    manifest = fit_path.parent / "trials" / f"trial-{trial_number:04d}" / "manifest.json"
    return json.loads(manifest.read_text())["evaluator_id"]


@pytest.fixture(scope="module")
def finished_fit(tmp_path_factory):
    fit_path = write_model_fit(tmp_path_factory.mktemp("status_fit"), n_trials=12)
    assert main(["fit", str(fit_path)]) == 0
    return fit_path


def test_status_json_after_fit_has_every_field(finished_fit, capsys):
    status = status_json(capsys, finished_fit)
    assert set(status) == STATUS_KEYS
    assert status["fit_name"] == "toy"
    assert status["source"] == "database" and status["fit_running"] is False
    assert status["evaluator_id"] == manifest_evaluator_id(finished_fit)
    assert status["counts"] == {"rendered": 0, "submitted": 0, "complete": 12, "failed": 0, "cancelled": 0}
    assert status["running"] == []
    assert status["unscored"] == [] and status["other_evaluators"] == {}
    assert status["failure_streak"] == 0
    assert status["cleanup_failed"] == []
    assert status["budget"]["complete"] == 12 and status["budget"]["n_trials"] == 12
    assert status["study_name"] == "toy"
    assert status["budget"]["max_hours"] is None and status["budget"]["hours_elapsed"] >= 0


def test_status_top_is_ten_by_default_sorted_by_loss_and_top_flag_overrides(finished_fit, capsys):
    top = status_json(capsys, finished_fit)["top"]
    assert len(top) == 10
    assert [entry["loss"] for entry in top] == sorted(entry["loss"] for entry in top)
    assert {"trial_number", "loss", "params"} <= set(top[0])
    assert [entry["trial_number"] for entry in status_json(capsys, finished_fit, "--top", "3")["top"]] == [
        entry["trial_number"] for entry in top[:3]
    ]


def test_status_table_shows_every_field(finished_fit, capsys):
    output = run_ok(capsys, "status", finished_fit)
    for label in ("evaluator", "states:", "complete 12", "budget (Study 'toy'):", "12/12", "failure streak: 0", "running: none", "top 10 by loss"):
        assert label in output, label
    best_trial = status_json(capsys, finished_fit)["top"][0]["trial_number"]
    assert re.search(rf"^\s+1\s+{best_trial}\s", output, re.MULTILINE), "rank 1 row names the best Trial"


def test_best_json_matches_plain_best_and_status_top(finished_fit, capsys):
    plain = run_ok(capsys, "best", finished_fit)
    best = json.loads(run_ok(capsys, "best", finished_fit, "--json"))
    assert best["evaluator_id"] == manifest_evaluator_id(finished_fit)
    assert best["best"] == status_json(capsys, finished_fit)["top"][0]
    assert f"trial {best['best']['trial_number']}  loss" in plain
    assert best["unscored"] == []


def test_status_without_database_fails_clearly(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path)
    assert main(["status", str(fit_path)]) == 1
    assert "no Trial database" in capsys.readouterr().err


def test_edited_evaluator_leaves_old_scores_unranked_until_selected(tmp_path, capsys):
    fit_path = write_model_fit(tmp_path, n_trials=3)
    assert main(["fit", str(fit_path)]) == 0
    old_evaluator = manifest_evaluator_id(fit_path)
    old_best = json.loads(run_ok(capsys, "best", fit_path, "--json"))["best"]

    with open(tmp_path / "evaluate.py", "a") as evaluator_file:
        evaluator_file.write("# changed\n")

    status = status_json(capsys, fit_path)
    assert status["evaluator_id"] != old_evaluator
    assert status["top"] == [] and status["unscored"] == [1, 2, 3]
    assert status["other_evaluators"] == {old_evaluator: 3}
    capsys.readouterr()
    assert main(["best", str(fit_path)]) == 1
    error = capsys.readouterr().err
    assert "no complete Trial scored by evaluator" in error and "unscored" in error and old_evaluator in error
    assert main(["best", str(fit_path), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["best"] is None

    selected = status_json(capsys, fit_path, "--evaluator-id", old_evaluator)
    assert selected["evaluator_id"] == old_evaluator and len(selected["top"]) == 3 and selected["unscored"] == []
    assert json.loads(run_ok(capsys, "best", fit_path, "--json", "--evaluator-id", old_evaluator))["best"] == old_best


def test_status_shows_failure_streak_and_failed_count_after_breaker_trip(tmp_path, capsys):
    fit_path = write_crashing_fit(tmp_path, ["trial-0002", "trial-0003"], n_trials=4, circuit_breaker=2)
    assert main(["fit", str(fit_path)]) == 1
    status = status_json(capsys, fit_path)
    assert status["failure_streak"] == 2
    assert status["counts"]["failed"] == 2 and status["counts"]["complete"] == 1


def test_status_and_best_read_the_live_snapshot_during_a_fit(tmp_path, capsys):
    fit_path = write_logging_fit(tmp_path, n_trials=5, sleeps={"trial-0001": 0.1, "default": 1.5})
    fitter = start_fitter(fit_path)
    try:
        wait_for_runs(tmp_path, 3)
        live = status_json(capsys, fit_path)
        assert live["source"] == "snapshot" and live["fit_running"] is True
        assert live["counts"]["complete"] >= 1
        assert live["running"] and all({"trial_number", "job_id", "submitted_at"} <= set(entry) for entry in live["running"])
        assert live["counts"]["submitted"] == len(live["running"])
        assert live["budget"]["n_trials"] == 5
        table = run_ok(capsys, "status", fit_path)
        assert "fitter running" in table and "running:" in table and "running: none" not in table
        assert json.loads(run_ok(capsys, "best", fit_path, "--json"))["best"]["trial_number"] >= 1
    finally:
        fitter.communicate(timeout=60)
    assert fitter.returncode == 0
    after = status_json(capsys, fit_path)
    assert after["source"] == "database" and after["fit_running"] is False
    assert after["counts"]["complete"] == 5 and after["running"] == []


def test_status_budget_counts_the_current_study_as_the_fitter_does_live_and_after(tmp_path, capsys):
    """After toy completes 3/3, toy-2 runs: the budget counts toy-2's Trials only, as FitLoop.may_submit does."""
    quick = {f"trial-{number:04d}": 0.1 for number in range(1, 5)}  # toy's 3 and toy-2's smoke run
    fit_path = write_logging_fit(tmp_path, n_trials=3, sleeps={**quick, "default": 1.5})
    assert main(["fit", str(fit_path)]) == 0
    fitter = start_fitter(fit_path, "--new-study")
    try:
        wait_for_runs(tmp_path, 6)  # toy's 3, toy-2's smoke run, then its next Trials
        live = status_json(capsys, fit_path)
        assert live["source"] == "snapshot" and live["study_name"] == "toy-2"
        assert live["budget"]["complete"] == live["counts"]["complete"] - 3 >= 1
        assert "budget (Study 'toy-2'): " in run_ok(capsys, "status", fit_path)
    finally:
        fitter.communicate(timeout=60)
    assert fitter.returncode == 0
    after = status_json(capsys, fit_path)
    assert after["source"] == "database" and after["study_name"] == "toy-2"
    assert after["counts"]["complete"] == 6
    assert after["budget"]["complete"] == after["budget"]["n_trials"] == 3, "the fitter stopped at toy-2's 3"


def test_status_budget_from_a_snapshot_without_a_study_name_counts_every_trial(finished_fit):
    """A snapshot by a fitter older than --new-study names no Study; its database then holds one."""
    snapshot = fit_status.read_snapshot(finished_fit.parent / "trials")
    del snapshot["study_name"]
    view = fit_status.view_from_snapshot(snapshot)
    summary = fit_status.summarise(fit_spec.load(finished_fit), view, manifest_evaluator_id(finished_fit))
    assert summary["study_name"] is None and summary["budget"]["complete"] == 12
