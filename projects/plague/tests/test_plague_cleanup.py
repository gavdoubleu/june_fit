"""Plague Cleanup: the Trial summary, its round trip through the Evaluator, and a killed Cleanup.

Run (needs h5py, scipy, pyyaml):
    uv run --no-project --with h5py,scipy,pyyaml,pytest --with-editable . pytest projects/plague/tests/test_plague_cleanup.py
"""
import json
import shutil
import sys
from pathlib import Path

import h5py
import numpy as np
import pytest

PROJECT_DIRECTORY = Path(__file__).parents[1]
sys.path.insert(0, str(PROJECT_DIRECTORY))
import cleanup  # noqa: E402
import evaluate  # noqa: E402

DATA_DIRECTORY = PROJECT_DIRECTORY / "data"
FIXTURE_TRIAL_DIRECTORY = Path(__file__).parent / "fixtures" / "trial"
# A narrow shift range keeps the fixture scoring quick; the round trip does not depend on it.
FAST = ("--shift-min", "-5", "--shift-max", "5")


@pytest.fixture
def trial(tmp_path):
    """A writable copy of the fixture Trial dir."""
    return Path(shutil.copytree(FIXTURE_TRIAL_DIRECTORY, tmp_path / "trial"))


def run_dir(trial_dir):
    return trial_dir / "run"


def score(trial_dir, result_path, *settings):
    exit_code = evaluate.main(
        ["--trial-dir", str(trial_dir), "--data", str(DATA_DIRECTORY), "--out", str(result_path), *FAST, *settings])
    return exit_code, json.loads(result_path.read_text())


def clean(trial_dir):
    return cleanup.main(["--trial-dir", str(trial_dir), "--run-id", "run"])


def assert_inputs_equal(left, right):
    assert left.start_date == right.start_date
    assert (left.population, left.ever_infected) == (right.population, right.ever_infected)
    for name in ("death_times", "death_geo_unit_ids"):
        assert getattr(left, name).dtype == getattr(right, name).dtype
        np.testing.assert_array_equal(getattr(left, name), getattr(right, name))


# Evaluator input.


def test_evaluator_input_save_and_load_round_trip(tmp_path, trial):
    built = evaluate.read_events(run_dir(trial))
    path = tmp_path / "input.h5"
    with h5py.File(path, "w") as summary:
        summary.attrs["format_version"] = evaluate.TRIAL_SUMMARY_FORMAT_VERSION
        evaluate.save_evaluator_input(summary, built)
    assert_inputs_equal(evaluate.load_evaluator_input(path), built)


def test_events_file_is_read_before_the_summary(trial):
    clean(trial)
    shutil.copy(FIXTURE_TRIAL_DIRECTORY / "run" / evaluate.EVENTS_FILE, run_dir(trial) / evaluate.EVENTS_FILE)
    with h5py.File(run_dir(trial) / evaluate.TRIAL_SUMMARY_FILE, "a") as summary:
        summary.attrs["format_version"] = 999  # would fail if read
    assert evaluate.read_run(run_dir(trial)).deaths == evaluate.read_events(run_dir(trial)).deaths


def test_neither_events_file_nor_summary_fails(tmp_path, trial):
    (run_dir(trial) / evaluate.EVENTS_FILE).unlink()
    exit_code, result = score(trial, tmp_path / "result.json")
    assert exit_code == 1 and result["status"] == "failed"
    assert "not found" in result["diagnostics"]["reason"]


def test_unknown_summary_format_version_fails(tmp_path, trial):
    assert clean(trial) == 0
    with h5py.File(run_dir(trial) / evaluate.TRIAL_SUMMARY_FILE, "a") as summary:
        summary.attrs["format_version"] = 999
    exit_code, result = score(trial, tmp_path / "result.json")
    assert exit_code == 1 and "format version 999" in result["diagnostics"]["reason"]


def test_unreadable_summary_fails(tmp_path, trial):
    assert clean(trial) == 0
    (run_dir(trial) / evaluate.TRIAL_SUMMARY_FILE).write_bytes(b"not hdf5")
    exit_code, result = score(trial, tmp_path / "result.json")
    assert exit_code == 1 and "HDF5" in result["diagnostics"]["reason"]


# Round trip.


def test_rescore_from_the_summary_matches_the_events_file(tmp_path, trial):
    before_code, before = score(trial, tmp_path / "before.json")
    assert clean(trial) == 0
    assert not (run_dir(trial) / evaluate.EVENTS_FILE).exists()
    after_code, after = score(trial, tmp_path / "after.json")
    assert before_code == after_code == 0
    assert after["loss"] == before["loss"]
    assert after["terms"] == before["terms"]
    assert after["diagnostics"] == before["diagnostics"]


def test_summary_rescore_honours_changed_scoring_settings(tmp_path, trial):
    _, from_events = score(trial, tmp_path / "events.json", "--tenant-fraction", "0.13")
    clean(trial)
    _, from_summary = score(trial, tmp_path / "summary.json", "--tenant-fraction", "0.13")
    assert from_summary["loss"] == from_events["loss"]


# Trial summary contents.


def test_summary_holds_totals_and_rates_and_no_fitter_values(trial):
    built = evaluate.read_events(run_dir(trial))
    clean(trial)
    with h5py.File(run_dir(trial) / evaluate.TRIAL_SUMMARY_FILE, "r") as summary:
        assert summary.attrs["format_version"] == evaluate.TRIAL_SUMMARY_FORMAT_VERSION
        assert summary.attrs["total_deaths"] == built.deaths
        assert summary.attrs["mortality_rate"] == built.deaths / built.population
        assert summary.attrs["morbidity_rate"] == built.ever_infected / built.population
        names = set(summary.attrs) | set(summary.keys())
        assert not names & {"seed", "params", "fit_parameters"}
        assert all(dataset.compression == "gzip" for dataset in summary.values())


def test_cleanup_keeps_run_configs(trial):
    clean(trial)
    assert (run_dir(trial) / "configs" / "simulation.yaml").is_file()
    assert sorted(path.name for path in run_dir(trial).iterdir()) == ["configs", evaluate.TRIAL_SUMMARY_FILE]


# A killed or repeated Cleanup.


def test_temporary_file_left_by_a_killed_cleanup_is_ignored_and_replaced(tmp_path, trial):
    temporary = run_dir(trial) / cleanup.TEMPORARY_SUMMARY_FILE
    temporary.write_bytes(b"half written")
    exit_code, _ = score(trial, tmp_path / "result.json")
    assert exit_code == 0
    assert clean(trial) == 0
    assert not temporary.exists()
    assert score(trial, tmp_path / "again.json")[0] == 0


def test_killed_after_rename_leaves_events_and_summary_and_rerun_finishes(tmp_path, trial):
    """Kill between rename and delete: both files there; the Evaluator reads events; Cleanup again ends it."""
    clean(trial)
    shutil.copy(FIXTURE_TRIAL_DIRECTORY / "run" / evaluate.EVENTS_FILE, run_dir(trial) / evaluate.EVENTS_FILE)
    assert score(trial, tmp_path / "both.json")[0] == 0
    assert clean(trial) == 0
    assert not (run_dir(trial) / evaluate.EVENTS_FILE).exists()
    assert score(trial, tmp_path / "summary.json")[0] == 0


def test_mismatch_on_reread_keeps_the_events_file(trial, monkeypatch):
    real_load = evaluate.load_evaluator_input

    def corrupt_load(path):
        loaded = real_load(path)
        return evaluate.EvaluatorInput(loaded.start_date, loaded.population + 1, loaded.ever_infected,
                                       loaded.death_times, loaded.death_geo_unit_ids)

    monkeypatch.setattr(evaluate, "load_evaluator_input", corrupt_load)
    assert clean(trial) == 1
    assert (run_dir(trial) / evaluate.EVENTS_FILE).is_file()
    assert not (run_dir(trial) / evaluate.TRIAL_SUMMARY_FILE).exists()


def test_cleanup_of_a_cleaned_trial_is_a_no_op(trial):
    assert clean(trial) == 0
    summary = run_dir(trial) / evaluate.TRIAL_SUMMARY_FILE
    written = summary.stat().st_mtime_ns
    assert clean(trial) == 0
    assert summary.stat().st_mtime_ns == written


def test_bad_events_file_fails_and_is_kept(trial):
    events = run_dir(trial) / evaluate.EVENTS_FILE
    events.write_bytes(events.read_bytes()[:1000])
    assert clean(trial) == 1
    assert events.is_file()
    assert not (run_dir(trial) / evaluate.TRIAL_SUMMARY_FILE).exists()


def test_cleanup_with_no_output_fails(trial):
    (run_dir(trial) / evaluate.EVENTS_FILE).unlink()
    assert clean(trial) == 1
