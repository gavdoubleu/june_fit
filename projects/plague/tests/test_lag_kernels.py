"""Lag-kernel derivation reads the in-project lag samples and fits one-sided lognormals.

Run (needs pandas, scipy):
    uv run --no-project --with pandas,h5py,scipy,pytest pytest projects/plague/tests
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

sys.path.insert(0, str(Path(__file__).parents[1] / "data"))
import derive_lag_kernels  # noqa: E402

RAW_DIRECTORY = Path(__file__).parents[1] / "data" / "raw"


@pytest.fixture(scope="module")
def derived():
    return derive_lag_kernels.derive()


def test_in_project_copy_is_read():
    for path in [derive_lag_kernels.DEATH_TO_INSTITUTION_PATH, derive_lag_kernels.PRESENTATION_PAIRS_PATH]:
        assert path.parent == RAW_DIRECTORY and path.is_file()


def test_lognormal_fit_recovers_known_parameters():
    sample = stats.lognorm.rvs(0.9, scale=20.0, size=20000, random_state=1)
    sigma, scale = derive_lag_kernels.fit_lognormal(sample)
    assert sigma == pytest.approx(0.9, rel=0.02) and scale == pytest.approx(20.0, rel=0.02)


def test_fit_rejects_non_positive_lags():
    with pytest.raises(ValueError, match="positive"):
        derive_lag_kernels.fit_lognormal(np.array([3.0, 0.0, 10.0]))


def test_death_to_institution_keeps_records_with_a_death_date():
    lags = derive_lag_kernels.death_to_institution_lags(derive_lag_kernels.DEATH_TO_INSTITUTION_PATH)
    assert len(lags) == 228 and lags.min() > 0


def test_death_to_presentation_drops_duplicate_events():
    lags = derive_lag_kernels.death_to_presentation_lags(derive_lag_kernels.PRESENTATION_PAIRS_PATH)
    assert sorted(lags) == [2, 3, 5, 16, 16, 21, 27, 41]


def test_empty_source_stops_derivation(tmp_path):
    empty = tmp_path / "BG2.csv"
    pd.read_csv(derive_lag_kernels.DEATH_TO_INSTITUTION_PATH, nrows=0).to_csv(empty, index=False)
    with pytest.raises(ValueError, match="lag samples"):
        derive_lag_kernels.death_to_institution_lags(empty)


def test_deconvolution_with_fixed_median_recovers_known_spread():
    random_state = np.random.default_rng(2)
    first = stats.lognorm.rvs(1.5, scale=5.0, size=4000, random_state=random_state)
    second = stats.lognorm.rvs(0.8, scale=15.0, size=4000, random_state=random_state)
    sigma, scale = derive_lag_kernels.deconvolved_lognormal(first + second, 0.8, 15.0, fixed_scale=5.0)
    assert scale == 5.0 and sigma == pytest.approx(1.5, abs=0.1)


def test_presentation_kernel_has_five_day_median(derived):
    presentation = derived["presentation"]
    assert presentation["scale_days"] == 5.0 and 1.5 < presentation["sigma"] < 2.2


def test_recorded_death_kernel_is_one_day_normal(derived):
    assert derived["death"] == {"distribution": "normal", "mean_days": 0.0, "sd_days": 1.0}


def test_written_parameters_match_a_fresh_derivation(derived):
    written = json.loads(derive_lag_kernels.PARAMETERS_PATH.read_text())
    for reference_type in ["institution", "presentation", "death"]:
        assert written[reference_type] == derived[reference_type]
