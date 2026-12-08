"""Loss helpers for evaluators: Poisson deviance, per-Data-source normalising, Share weighting.

Optional: the fitter never imports this; evaluators may. Poisson only.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from june_fit.trial_dir import TrialDir

MU_FLOOR = 1.0
SHARE_TOLERANCE = 1e-9
FAILED_STATUS = "failed"


def poisson_deviance(observed: Sequence[float], expected: Sequence[float], floor: float = MU_FLOOR) -> float:
    """D = 2 Σ [y ln(y/μ) − (y − μ)], with μ floored at `floor` and y ln(y/μ) = 0 where y = 0."""
    observed_array = np.asarray(observed, dtype=float)
    expected_array = np.asarray(expected, dtype=float)
    if observed_array.shape != expected_array.shape or observed_array.ndim != 1:
        raise ValueError(
            "observed and expected must be 1-D and the same length, "
            f"got shapes {observed_array.shape} and {expected_array.shape}"
        )
    if observed_array.size == 0:
        raise ValueError("observed and expected are empty")
    if not (np.all(np.isfinite(observed_array)) and np.all(np.isfinite(expected_array))):
        raise ValueError("observed and expected must be finite")
    if np.any(observed_array < 0):
        raise ValueError("observed counts must not be negative")
    expected_array = np.maximum(expected_array, floor)
    log_term = np.zeros_like(observed_array)
    positive = observed_array > 0
    log_term[positive] = observed_array[positive] * np.log(observed_array[positive] / expected_array[positive])
    return float(2 * np.sum(log_term - (observed_array - expected_array)))


def combine(
    deviances: Mapping[str, float],
    observed_counts: Mapping[str, float],
    shares: Mapping[str, float],
) -> float:
    """Share-weighted sum of each Data source's deviance normalised by its observed count.

    Weight w_k = share_k · Y_tot / Y_k, so the loss keeps the scale of a raw deviance.
    """
    sources = set(deviances)
    if set(observed_counts) != sources or set(shares) != sources:
        raise ValueError(
            "deviances, observed_counts and shares must name the same Data sources, got "
            f"{sorted(deviances)}, {sorted(observed_counts)} and {sorted(shares)}"
        )
    if any(share < 0 for share in shares.values()):
        raise ValueError(f"Shares must not be negative, got {dict(shares)}")
    if not math.isclose(sum(shares.values()), 1.0, abs_tol=SHARE_TOLERANCE):
        raise ValueError(f"Shares must sum to 1, got {sum(shares.values())}")
    if any(not count > 0 for count in observed_counts.values()):
        raise ValueError(f"observed counts must be positive to normalise, got {dict(observed_counts)}")
    observed_total = sum(observed_counts.values())
    return float(
        sum(shares[source] * observed_total / observed_counts[source] * deviances[source] for source in deviances)
    )


def write_result(trial_dir: Path | str, loss: float, terms: Any = None, diagnostics: Any = None) -> Path:
    """Write an ok result.json to the trial dir atomically; numpy scalars and arrays become plain JSON."""
    if not math.isfinite(loss):
        raise ValueError(f"loss must be finite, got {loss}; use write_failure for a failed evaluation")
    payload: dict[str, Any] = {"loss": float(loss), "status": "ok"}
    if terms is not None:
        payload["terms"] = terms
    if diagnostics is not None:
        payload["diagnostics"] = diagnostics
    return _write_atomically(TrialDir(Path(trial_dir)).result, payload)


def write_failure(trial_dir: Path | str, reason: str) -> Path:
    """Write a failed result.json with the reason; the fitter records the Trial as a Model failure."""
    return _write_atomically(
        TrialDir(Path(trial_dir)).result, {"loss": None, "status": FAILED_STATUS, "diagnostics": {"reason": reason}}
    )


def _to_plain_json(value: Any) -> Any:
    if isinstance(value, (np.generic, np.ndarray)):
        return value.tolist()
    raise TypeError(f"{type(value).__name__} is not JSON serialisable")


def _write_atomically(path: Path, payload: dict[str, Any]) -> Path:
    temporary_path = path.with_name(path.name + ".tmp")
    temporary_path.write_text(json.dumps(payload, default=_to_plain_json, allow_nan=False) + "\n")
    os.replace(temporary_path, path)
    return path
