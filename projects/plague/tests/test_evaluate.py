"""Plague Evaluator: lag kernels, Priest-death scorer, shift search, rate scorer, CLI failures and the e2e fixture.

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
from scipy import integrate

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


def default_settings(*flags):
    return evaluate.parse_arguments(["--trial-dir", "t", "--data", "d", "--out", "o", *flags])


def priest_deaths(regions, reference_types, reference_days):
    return evaluate.PriestDeaths(np.array(regions), np.array(reference_types), np.array(reference_days))


# Lag kernels.


@pytest.mark.parametrize("reference_type", ["institution", "presentation", "death"])
def test_kernel_is_normalised(reference_type):
    kernel = evaluate.lag_kernels(default_settings())[reference_type]
    lower = 0 if reference_type != "death" else -np.inf
    total = sum(integrate.quad(kernel.pdf, a, b, limit=200)[0] for a, b in [(lower, 1), (1, 100), (100, np.inf)])
    assert total == pytest.approx(1.0, abs=1e-6)


@pytest.mark.parametrize("reference_type", ["institution", "presentation"])
def test_one_sided_kernel_is_zero_below_zero(reference_type):
    kernel = evaluate.lag_kernels(default_settings())[reference_type]
    assert np.all(kernel.pdf(np.array([-100.0, -1.0, -1e-9, 0.0])) == 0)
    assert kernel.pdf(1.0) > 0


def test_kernel_parameters_are_honoured():
    kernels = evaluate.lag_kernels(default_settings(
        "--institution-kernel-scale", "30", "--presentation-kernel-scale", "8", "--death-kernel-sd", "2"))
    assert kernels["institution"].median() == pytest.approx(30)
    assert kernels["presentation"].median() == pytest.approx(8)
    assert kernels["death"].std() == pytest.approx(2) and kernels["death"].mean() == 0
    wide = evaluate.lag_kernels(default_settings("--institution-kernel-sigma", "1.5"))["institution"]
    assert wide.std() > kernels["institution"].std()


def test_kernel_needs_positive_parameters():
    with pytest.raises(ValueError, match="death_kernel_sd"):
        evaluate.lag_kernels(default_settings("--death-kernel-sd", "0"))


# Priest-death scorer.


KERNELS = evaluate.lag_kernels(default_settings())


def score(targets, deaths_by_region, shifts=(0,), background_floor=0.01, window_days=600):
    return evaluate.score_priest_deaths(targets, deaths_by_region, KERNELS, background_floor, window_days, shifts)


def test_region_without_deaths_scores_at_floor():
    targets = priest_deaths([7, 7, 9], ["institution", "presentation", "death"], [50, 80, 100])
    scores = score(targets, {9: np.array([99.5, 100.2])}, background_floor=0.02, window_days=500)
    assert scores.regions_without_deaths == 1
    floor_only = -2 * math.log(0.02 / 500)
    death_term = -2 * math.log(0.98 * np.mean(KERNELS["death"].pdf(100 - np.array([99.5, 100.2]))) + 0.02 / 500)
    assert scores.deviance_by_shift[0] == pytest.approx(2 * floor_only + death_term)
    assert scores.at_floor_by_shift[0] == 2


def test_deaths_after_the_record_leave_the_floor_only():
    targets = priest_deaths([1], ["institution"], [100])
    scores = score(targets, {1: np.array([150.0, 200.0])})
    assert scores.deviance_by_shift[0] == pytest.approx(-2 * math.log(0.01 / 600))


def test_denser_deaths_near_the_date_lower_the_deviance():
    targets = priest_deaths([1], ["institution"], [100])
    near = score(targets, {1: np.array([75.0, 78.0, 80.0, 20.0])}).deviance_by_shift[0]
    far = score(targets, {1: np.array([75.0, 20.0, 15.0, 10.0])}).deviance_by_shift[0]
    assert near < far


def test_later_records_move_the_optimum_later():
    rng = np.random.default_rng(3)
    death_times = rng.normal(150, 30, size=500)
    shifts = np.arange(-30, 121)

    def best_shift(record_offset):
        reference_days = np.round(np.quantile(death_times, np.linspace(0.05, 0.95, 40)) + 21 + record_offset)
        targets = priest_deaths([1] * 40, ["institution"] * 40, reference_days.astype(int))
        losses = score(targets, {1: death_times}, shifts).deviance_by_shift
        return shifts[evaluate.choose_shift(shifts, losses)[0]]

    assert best_shift(40) - best_shift(0) == pytest.approx(40, abs=3)


def test_records_outside_the_scoring_window_are_left_out_and_counted():
    targets = priest_deaths([1, 1, 1, 1, 1], ["death"] * 5, [-3, 0, 10, 99, 100])
    kept, before, after = evaluate.priest_deaths_in_window(targets, window_days=100)
    assert (before, after) == (1, 1)
    assert list(kept.reference_days) == [0, 10, 99]


def test_scoring_window_includes_both_ends():
    import datetime
    assert evaluate.scoring_window_days(datetime.date(1348, 6, 1), datetime.date(1348, 6, 10)) == 10
    with pytest.raises(ValueError, match="before the run start"):
        evaluate.scoring_window_days(datetime.date(1348, 6, 1), datetime.date(1348, 5, 1))


@pytest.mark.parametrize("background_floor", [0.0, 1.5])
def test_background_floor_must_be_a_share(background_floor):
    with pytest.raises(ValueError, match="Background floor"):
        score(priest_deaths([1], ["death"], [5]), {}, background_floor=background_floor)


# Shift search.


def test_shift_search_recovers_known_shift():
    rng = np.random.default_rng(1348)
    true_shift = 37
    regions = rng.integers(0, 20, size=3000)
    death_times = rng.gamma(9, 15, size=3000)
    deaths_by_region = {region: death_times[regions == region] for region in range(20)}
    record_regions = rng.integers(0, 20, size=400)
    record_days = np.array([rng.choice(deaths_by_region[region]) for region in record_regions])
    record_days += true_shift + KERNELS["institution"].rvs(size=400, random_state=rng)
    targets = priest_deaths(record_regions, ["institution"] * 400, np.round(record_days).astype(int))
    shifts = np.arange(-30, 121)
    losses = score(targets, deaths_by_region, shifts, window_days=900).deviance_by_shift
    index, at_edge = evaluate.choose_shift(shifts, losses)
    assert shifts[index] == pytest.approx(true_shift, abs=3) and not at_edge


def test_shift_on_range_edge_is_flagged():
    shifts = np.arange(-5, 6)
    assert evaluate.choose_shift(shifts, -shifts.astype(float)) == (10, True)
    assert evaluate.choose_shift(shifts, shifts.astype(float)) == (0, True)
    assert evaluate.choose_shift(shifts, np.abs(shifts - 2.0)) == (7, False)


def test_ties_go_to_the_shift_closest_to_zero():
    shifts = np.arange(-5, 6)
    assert evaluate.choose_shift(shifts, np.ones(11)) == (5, False)
    assert evaluate.choose_shift(shifts, np.where(np.abs(shifts) == 3, 0.0, 1.0)) == (2, False)
    assert evaluate.choose_shift(np.arange(4, 9), np.ones(5)) == (0, True)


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


def test_fixture_shift_search_and_priest_diagnostics(tmp_path):
    _, result = run_evaluator(FIXTURE_TRIAL_DIRECTORY, tmp_path / "result.json")
    diagnostics, shift = result["diagnostics"], result["terms"]["day0_shift"]
    assert diagnostics["shifts"] == [-30, 120] and len(diagnostics["loss_by_shift"]) == 151
    assert result["loss"] == pytest.approx(min(diagnostics["loss_by_shift"]))
    assert diagnostics["loss_by_shift"][shift + 30] == pytest.approx(result["loss"])
    assert 0 < shift < 120 and not diagnostics["day0_shift_at_range_edge"]
    assert diagnostics["priest_deaths_after_data_cut_off"] == 3 and diagnostics["priest_deaths_before_run_start"] == 0
    assert result["terms"]["sources"]["priest_deaths"]["observation_count"] == diagnostics["priest_deaths_scored"] == 4875
    # The fixture keeps people of only 300 Priest-death Regions (plus Court-roll Regions): most have no deaths.
    assert diagnostics["priest_death_regions"] / 2 < diagnostics["priest_death_regions_without_deaths"]
    assert diagnostics["priest_death_regions_without_deaths"] < diagnostics["priest_death_regions"]
    assert 0 < diagnostics["priest_deaths_at_floor"] < diagnostics["priest_deaths_scored"]


def test_data_cut_off_reaches_the_score(tmp_path):
    _, result = run_evaluator(FIXTURE_TRIAL_DIRECTORY, tmp_path / "result.json", "--data-cut-off", "1349-06-30")
    diagnostics = result["diagnostics"]
    assert diagnostics["scoring_window_days"] == 395
    assert diagnostics["priest_deaths_after_data_cut_off"] > 3
    assert diagnostics["priest_deaths_scored"] == 4878 - diagnostics["priest_deaths_after_data_cut_off"]


def test_inverted_shift_range_is_rejected():
    with pytest.raises(SystemExit):
        default_settings("--shift-min", "10", "--shift-max", "5")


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
