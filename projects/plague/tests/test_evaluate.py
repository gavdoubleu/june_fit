"""Plague Evaluator: rate scorer, CLI failures and the end-to-end fixture.

Run (needs h5py, pandas, scipy, pyyaml):
    uv run --no-project --with pandas,h5py,scipy,pyyaml,pytest --with-editable . pytest projects/plague/tests
"""
import json
import math
import shutil
import sys
from pathlib import Path

import h5py
import numpy as np
import pytest

PROJECT_DIRECTORY = Path(__file__).parents[1]
sys.path.insert(0, str(PROJECT_DIRECTORY))
import evaluate  # noqa: E402

DATA_DIRECTORY = PROJECT_DIRECTORY / "data"
FIXTURE_TRIAL_DIRECTORY = Path(__file__).parent / "fixtures" / "trial"
SOURCES = {"priest_deaths", "court_rolls", "mortality_rate", "morbidity_rate"}


def run_evaluator(trial_dir, result_path, *settings):
    exit_code = evaluate.main(
        ["--trial-dir", str(trial_dir), "--data", str(DATA_DIRECTORY), "--out", str(result_path), *settings]
    )
    return exit_code, json.loads(result_path.read_text())


@pytest.fixture
def trial_copy(tmp_path):
    """A writable copy of the fixture Trial dir."""
    return Path(shutil.copytree(FIXTURE_TRIAL_DIRECTORY, tmp_path / "trial"))


# Rate scorer.


def test_rate_deviance_is_zero_at_target():
    assert evaluate.rate_deviance(0.5, 0.5, 0.1) == 0


def test_rate_deviance_is_squared_standardised_error():
    assert evaluate.rate_deviance(0.3, 0.5, 0.1) == pytest.approx(4.0)
    assert evaluate.rate_deviance(0.7, 0.5, 0.1) == pytest.approx(4.0)


def test_rate_deviance_falls_as_sd_widens():
    assert evaluate.rate_deviance(0.3, 0.5, 0.2) < evaluate.rate_deviance(0.3, 0.5, 0.1)


@pytest.mark.parametrize("sd", [0.0, -0.1])
def test_rate_deviance_needs_positive_sd(sd):
    with pytest.raises(ValueError, match="sd"):
        evaluate.rate_deviance(0.3, 0.5, sd)


# Settings.


def test_kernel_defaults_match_derived_parameters():
    kernels = json.loads((DATA_DIRECTORY / "lag-kernel-parameters.json").read_text())
    defaults = evaluate.parse_arguments(["--trial-dir", "t", "--data", "d", "--out", "o"])
    assert defaults.institution_kernel_sigma == kernels["institution"]["sigma"]
    assert defaults.institution_kernel_scale == kernels["institution"]["scale_days"]
    assert defaults.presentation_kernel_sigma == kernels["presentation"]["sigma"]
    assert defaults.presentation_kernel_scale == kernels["presentation"]["scale_days"]
    assert defaults.death_kernel_sd == kernels["death"]["sd_days"]


def test_every_scoring_setting_is_a_flag():
    settings = evaluate.parse_arguments(["--trial-dir", "t", "--data", "d", "--out", "o"])
    for name in ["share_priest_deaths", "share_court_rolls", "share_mortality_rate", "share_morbidity_rate",
                 "background_floor", "institution_kernel_sigma", "institution_kernel_scale",
                 "presentation_kernel_sigma", "presentation_kernel_scale", "death_kernel_sd",
                 "tenant_fraction", "expected_count_floor", "taper_midpoint", "taper_width",
                 "mortality_target", "mortality_sd", "morbidity_target", "morbidity_sd",
                 "shift_min", "shift_max", "data_cut_off"]:
        assert hasattr(settings, name), name


# End to end on the fixture.


def test_fixture_result_has_full_shape(tmp_path):
    exit_code, result = run_evaluator(FIXTURE_TRIAL_DIRECTORY, tmp_path / "result.json")
    assert exit_code == 0
    assert result["status"] == "ok" and math.isfinite(result["loss"])
    sources = result["terms"]["sources"]
    assert set(sources) == SOURCES
    for term in sources.values():
        assert set(term) == {"deviance", "observation_count", "share", "weighted_contribution"}
        assert term["observation_count"] > 0
    assert {source: term["share"] for source, term in sources.items()} == {
        "priest_deaths": 0.5, "court_rolls": 0.5, "mortality_rate": 0.0, "morbidity_rate": 0.0}
    assert sum(term["weighted_contribution"] for term in sources.values()) == pytest.approx(result["loss"])
    assert -30 <= result["terms"]["day0_shift"] <= 120


def test_share_zero_rate_is_reported_but_does_not_count(tmp_path):
    _, result = run_evaluator(FIXTURE_TRIAL_DIRECTORY, tmp_path / "result.json")
    mortality = result["terms"]["sources"]["mortality_rate"]
    assert mortality["deviance"] > 0 and mortality["weighted_contribution"] == 0


def test_fixture_rates_are_simulated_counts_over_population(tmp_path):
    _, result = run_evaluator(FIXTURE_TRIAL_DIRECTORY, tmp_path / "result.json")
    diagnostics = result["diagnostics"]
    assert diagnostics["run_start_date"] == "1348-06-01"
    assert diagnostics["simulated_mortality_rate"] == pytest.approx(
        diagnostics["simulated_deaths"] / diagnostics["population"])
    assert diagnostics["simulated_morbidity_rate"] == pytest.approx(
        diagnostics["ever_infected"] / diagnostics["population"])
    assert 0 < diagnostics["simulated_mortality_rate"] <= diagnostics["simulated_morbidity_rate"] <= 1


def test_rate_settings_reach_the_loss(tmp_path):
    _, result = run_evaluator(
        FIXTURE_TRIAL_DIRECTORY, tmp_path / "result.json",
        "--share-priest-deaths", "0.25", "--share-court-rolls", "0.25",
        "--share-mortality-rate", "0.25", "--share-morbidity-rate", "0.25",
    )
    diagnostics, sources = result["diagnostics"], result["terms"]["sources"]
    expected = ((diagnostics["simulated_mortality_rate"] - 0.5) / 0.1) ** 2
    assert sources["mortality_rate"]["deviance"] == pytest.approx(expected)
    assert result["loss"] > 0


# Failures.


def assert_failed(exit_code, result, reason_fragment):
    assert exit_code == 1
    assert result["status"] == "failed" and result["loss"] is None
    assert reason_fragment in result["diagnostics"]["reason"]


def test_missing_output_fails(tmp_path, trial_copy):
    (trial_copy / "run" / "simulation_events.h5").unlink()
    assert_failed(*run_evaluator(trial_copy, tmp_path / "result.json"), "not found")


def test_missing_run_config_fails(tmp_path, trial_copy):
    (trial_copy / "run" / "configs" / "simulation.yaml").unlink()
    assert_failed(*run_evaluator(trial_copy, tmp_path / "result.json"), "run config not found")


def test_run_config_without_start_date_fails(tmp_path, trial_copy):
    (trial_copy / "run" / "configs" / "simulation.yaml").write_text("time: {end_date: '1350-03-01'}\n")
    assert_failed(*run_evaluator(trial_copy, tmp_path / "result.json"), "start_date")


def test_truncated_output_fails(tmp_path, trial_copy):
    events_path = trial_copy / "run" / "simulation_events.h5"
    events_path.write_bytes(events_path.read_bytes()[:1000])
    assert_failed(*run_evaluator(trial_copy, tmp_path / "result.json"), "HDF5")


def test_output_missing_a_dataset_fails(tmp_path, trial_copy):
    with h5py.File(trial_copy / "run" / "simulation_events.h5", "a") as events:
        del events["events/infections"]
    assert_failed(*run_evaluator(trial_copy, tmp_path / "result.json"), "events/infections")


def test_death_of_unknown_person_fails(tmp_path, trial_copy):
    with h5py.File(trial_copy / "run" / "simulation_events.h5", "a") as events:
        deaths = events["events/deaths"][:]
        deaths["person_id"][0] = np.iinfo(deaths["person_id"].dtype).max
        del events["events/deaths"]
        events.create_dataset("events/deaths", data=deaths)
    assert_failed(*run_evaluator(trial_copy, tmp_path / "result.json"), "missing from /lookups/people")


def test_non_finite_death_time_fails(tmp_path, trial_copy):
    with h5py.File(trial_copy / "run" / "simulation_events.h5", "a") as events:
        deaths = events["events/deaths"][:]
        deaths["time"][0] = np.nan
        del events["events/deaths"]
        events.create_dataset("events/deaths", data=deaths)
    assert_failed(*run_evaluator(trial_copy, tmp_path / "result.json"), "death times")


def test_non_finite_loss_fails(tmp_path):
    exit_code, result = run_evaluator(
        FIXTURE_TRIAL_DIRECTORY, tmp_path / "result.json",
        "--share-priest-deaths", "0.25", "--share-court-rolls", "0.25", "--share-mortality-rate", "0.5",
        "--mortality-sd", "1e-300",
    )
    assert_failed(exit_code, result, "not finite")
