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


def test_written_parameters_match_a_fresh_derivation():
    written = json.loads(derive_lag_kernels.PARAMETERS_PATH.read_text())
    derived = derive_lag_kernels.derive()
    for reference_type in ["institution", "presentation"]:
        for key in ["sigma", "scale_days", "sample_size"]:
            assert written[reference_type][key] == derived[reference_type][key]
