"""Derive the Priest-death lag kernels: one-sided lognormals over days from death to record.

Institution kernel: death to institution, Lichfield BG2; records with no death
date are dropped (n = 228).
Presentation kernel: death to presentation, median fixed at 5 d; sigma fitted
by deconvolving death to institution (BG2) by presentation to institution
(CleanPriests, positive lags). The free deconvolution is ill-posed (median
about 2 d, heavy tail) and the direct death-to-presentation pairs are too few
(n = 8, median 16 d), so the median is set by judgement and BG2 gives only the
spread. Both alternatives are stored under "not_used". Decided 2026-12-13.
Recorded death dates: the actual date is known, so a normal of sd 1 d, centred
on 0 (two-sided, unlike the others).

Reads only the in-project copies in raw/ (provenance: raw/README.md).

Usage (needs pandas, scipy):
    python derive_lag_kernels.py
Writes lag-kernel-parameters.json beside this file.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import optimize, stats

DATA_DIRECTORY = Path(__file__).parent
RAW_DIRECTORY = DATA_DIRECTORY / "raw"
DEATH_TO_INSTITUTION_PATH = RAW_DIRECTORY / "BG2.csv"
PRESENTATION_PAIRS_PATH = RAW_DIRECTORY / "CleanPriests.csv"
PARAMETERS_PATH = DATA_DIRECTORY / "lag-kernel-parameters.json"
DATE_FORMAT = "%d/%m/%y"  # two-digit years are 13yy; only differences are used
DECONVOLUTION_GRID_STEP_DAYS = 0.05
DECONVOLUTION_GRID_END_DAYS = 800.0
PRESENTATION_MEDIAN_DAYS = 5.0
RECORDED_DEATH_SD_DAYS = 1.0


def read_lag_samples(path):
    frame = pd.read_csv(path)
    if frame.empty:
        raise ValueError(f"No lag samples in {path}")
    return frame


def days_between(frame, start_column, end_column):
    start = pd.to_datetime(frame[start_column], format=DATE_FORMAT)
    end = pd.to_datetime(frame[end_column], format=DATE_FORMAT)
    return (end - start).dt.days.to_numpy()


def death_to_institution_lags(path):
    """Days from death to institution for BG2 records that have a death date."""
    frame = read_lag_samples(path).dropna(subset=["Death Date"])
    return days_between(frame, "Death Date", "Inst Date")


def death_to_presentation_lags(path):
    """Days from death to presentation for distinct confirmed pairs with a death date."""
    frame = read_lag_samples(path).dropna(subset=["Death Date"])
    frame = frame.drop_duplicates(subset=["Benefice", "Death Date", "Pres Date", "Inst Date"])
    return days_between(frame, "Death Date", "Pres Date")


def presentation_to_institution_lags(path):
    """Days from presentation to institution, positive only (one pair is negative: a date error)."""
    lags = days_between(read_lag_samples(path), "Pres Date", "Inst Date")
    return lags[lags > 0]


def fit_lognormal(lags):
    """Maximum-likelihood lognormal (location 0); return (sigma, scale in days)."""
    lags = np.asarray(lags, dtype=float)
    if (lags <= 0).any():
        raise ValueError("Lags must be positive for a lognormal fit")
    sigma, _, scale = stats.lognorm.fit(lags, floc=0)
    return float(sigma), float(scale)


def deconvolved_lognormal(total_lags, second_sigma, second_scale, fixed_scale=None):
    """Lognormal first lag whose sum with a known lognormal second lag best fits total_lags.

    With fixed_scale, only sigma is fitted. Return (sigma, scale in days)."""
    grid = np.arange(DECONVOLUTION_GRID_STEP_DAYS / 2, DECONVOLUTION_GRID_END_DAYS, DECONVOLUTION_GRID_STEP_DAYS)
    second_density = stats.lognorm.pdf(grid, second_sigma, scale=second_scale)
    sum_grid = grid[0] * 2 + np.arange(len(grid)) * DECONVOLUTION_GRID_STEP_DAYS

    def negative_log_likelihood(parameters):
        sigma, log_scale = parameters
        if sigma <= 0.05:
            return np.inf
        first_density = stats.lognorm.pdf(grid, sigma, scale=np.exp(log_scale))
        total_density = np.convolve(first_density, second_density)[:len(grid)] * DECONVOLUTION_GRID_STEP_DAYS
        return -np.log(np.interp(total_lags, sum_grid, total_density)).sum()

    if fixed_scale is not None:
        result = optimize.minimize_scalar(lambda sigma: negative_log_likelihood([sigma, np.log(fixed_scale)]),
                                          bounds=(0.1, 3.0), method="bounded")
        return float(result.x), float(fixed_scale)
    result = optimize.minimize(negative_log_likelihood, [1.0, np.log(10.0)], method="Nelder-Mead")
    return float(result.x[0]), float(np.exp(result.x[1]))


def kernel_record(lags, source):
    sigma, scale = fit_lognormal(lags)
    return {"distribution": "lognormal", "sigma": round(sigma, 3), "scale_days": round(scale, 2), "median_days": float(np.median(lags)),
            "sample_size": int(len(lags)), "source": source}


def derive():
    institution_lags = death_to_institution_lags(DEATH_TO_INSTITUTION_PATH)
    presentation_lags = death_to_presentation_lags(PRESENTATION_PAIRS_PATH)
    second_lags = presentation_to_institution_lags(PRESENTATION_PAIRS_PATH)
    second_sigma, second_scale = fit_lognormal(second_lags)
    deconvolved_sigma, deconvolved_scale = deconvolved_lognormal(institution_lags, second_sigma, second_scale)
    presentation_sigma, _ = deconvolved_lognormal(institution_lags, second_sigma, second_scale,
                                                  fixed_scale=PRESENTATION_MEDIAN_DAYS)
    return {
        "institution": kernel_record(institution_lags, "raw/BG2.csv: death to institution, rows with a death date"),
        "presentation": {"distribution": "lognormal", "sigma": round(presentation_sigma, 3),
                         "scale_days": PRESENTATION_MEDIAN_DAYS,
                         "source": "median set at 5 d; sigma from deconvolving raw/BG2.csv by "
                                   "presentation_to_institution"},
        "death": {"distribution": "normal", "mean_days": 0.0, "sd_days": RECORDED_DEATH_SD_DAYS},
        "presentation_to_institution": kernel_record(second_lags, "raw/CleanPriests.csv: positive lags"),
        "not_used": {
            "free_deconvolution_presentation": {"distribution": "lognormal", "sigma": round(deconvolved_sigma, 3),
                                                "scale_days": round(deconvolved_scale, 2)},
            "direct_pairs_presentation": kernel_record(
                presentation_lags, "raw/CleanPriests.csv: death to presentation, distinct pairs with a death date"),
        },
    }


def main():
    parameters = derive()
    PARAMETERS_PATH.write_text(json.dumps(parameters, indent=2) + "\n")
    print(json.dumps(parameters, indent=2))


if __name__ == "__main__":
    main()
