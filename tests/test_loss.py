"""Loss helpers: Poisson deviance, per-Data-source normalising, Share weighting, result.json writer."""

import json
import math

import numpy as np
import pytest

from june_fit import loss
from june_fit.trial_dir import TrialDir
from june_fit.trial_frame import ResultError, read_result


def test_poisson_deviance_matches_hand_computed_value():
    # 2 * [(2 ln 2 - 1) + (0 + 3) + 0]
    observed, expected = [2, 0, 5], [1.0, 3.0, 5.0]
    assert loss.poisson_deviance(observed, expected) == pytest.approx(2 * (2 * math.log(2) - 1 + 3))


def test_expected_below_one_is_floored_at_one():
    # μ = [0, 0.25] scores as μ = [1, 1]: 2 * [(0 + 1) + (2 ln 2 - 1)]
    assert loss.poisson_deviance([0, 2], [0.0, 0.25]) == pytest.approx(4 * math.log(2))


def test_floor_is_configurable():
    assert loss.poisson_deviance([2], [0.5], floor=2.0) == pytest.approx(0.0)


@pytest.mark.parametrize(
    "observed, expected, message",
    [
        ([1, 2], [1.0], "same length"),
        ([-1], [1.0], "negative"),
        ([1], [float("nan")], "finite"),
        ([], [], "empty"),
    ],
)
def test_deviance_rejects_bad_series(observed, expected, message):
    with pytest.raises(ValueError, match=message):
        loss.poisson_deviance(observed, expected)


def test_combine_normalises_by_observed_count_then_weights_by_share():
    # w_k = share_k * Y_tot / Y_k with Y_tot = 350: 350 * (0.7 * 10/50 + 0.3 * 30/300)
    combined = loss.combine(
        deviances={"deaths": 10.0, "admissions": 30.0},
        observed_counts={"deaths": 50.0, "admissions": 300.0},
        shares={"deaths": 0.7, "admissions": 0.3},
    )
    assert combined == pytest.approx(350 * (0.7 * 10 / 50 + 0.3 * 30 / 300))


@pytest.mark.parametrize(
    "shares, observed_counts, message",
    [
        ({"deaths": 0.7, "admissions": 0.4}, {"deaths": 50.0, "admissions": 300.0}, "sum to 1"),
        ({"deaths": 1.2, "admissions": -0.2}, {"deaths": 50.0, "admissions": 300.0}, "negative"),
        ({"deaths": 1.0}, {"deaths": 50.0, "admissions": 300.0}, "same Data sources"),
        ({"deaths": 0.7, "admissions": 0.3}, {"deaths": 50.0}, "same Data sources"),
        ({"deaths": 0.7, "admissions": 0.3}, {"deaths": 0.0, "admissions": 300.0}, "positive"),
    ],
)
def test_combine_rejects_bad_shares_or_counts(shares, observed_counts, message):
    with pytest.raises(ValueError, match=message):
        loss.combine({"deaths": 10.0, "admissions": 30.0}, observed_counts, shares)


def test_written_result_is_accepted_by_trial_frame_parser(tmp_path):
    terms = {"deaths": np.float64(12.5), "admissions": {"England": np.int64(3)}}
    loss.write_result(TrialDir(tmp_path).result, 15.5, terms=terms, diagnostics={"days": 120})
    result = read_result(TrialDir(tmp_path).result)
    assert (result.loss, result.status) == (15.5, "ok")
    assert result.terms == {"deaths": 12.5, "admissions": {"England": 3}}
    assert result.diagnostics == {"days": 120}


@pytest.mark.parametrize("bad_loss", [float("nan"), float("inf")])
def test_writer_refuses_non_finite_loss(tmp_path, bad_loss):
    with pytest.raises(ValueError, match="finite"):
        loss.write_result(TrialDir(tmp_path).result, bad_loss)
    assert list(tmp_path.iterdir()) == []


def test_written_failure_is_rejected_by_trial_frame_parser_with_its_reason(tmp_path):
    loss.write_failure(TrialDir(tmp_path).result, "output/daily.csv missing")
    with pytest.raises(ResultError, match="failed"):
        read_result(TrialDir(tmp_path).result)
    written = json.loads(TrialDir(tmp_path).result.read_text())
    assert written["diagnostics"]["reason"] == "output/daily.csv missing"
