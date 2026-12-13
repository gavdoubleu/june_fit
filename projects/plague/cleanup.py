"""Plague Cleanup: keep a Trial summary of a scored Trial and delete its events file.

Run as (fit.yaml's `cleanup:`, after evaluate exits 0):
    python cleanup.py --trial-dir TRIAL_DIR [--run-id run]

Builds the Evaluator input from TRIAL_DIR/<run id>/simulation_events.h5, writes the Trial summary
(the Evaluator input plus total deaths and the Overall mortality and morbidity rates; model output
only) to a temporary name, reopens it and checks its Evaluator input matches, renames it to
trial_summary.h5, and only then deletes the events file. A killed Cleanup leaves either the events
file alone or the events file plus a complete summary; running it again finishes the job. It touches
only the run dir and keeps run/configs/. evaluate.py reads the summary when the events file is gone.

The summary's layout lives in evaluate.py (save_evaluator_input), so this file can change without
changing the Evaluator id.
"""

import argparse
import os
import sys
from pathlib import Path

import h5py
import numpy as np

import evaluate

TEMPORARY_SUMMARY_FILE = evaluate.TRIAL_SUMMARY_FILE + ".tmp"


class CleanupError(RuntimeError):
    """Cleanup could not write a summary it trusts; the events file is kept."""


def same_input(left, right):
    return (left.start_date == right.start_date and left.population == right.population
            and left.ever_infected == right.ever_infected
            and all(getattr(left, name).dtype == getattr(right, name).dtype
                    and np.array_equal(getattr(left, name), getattr(right, name))
                    for name in ("death_times", "death_geo_unit_ids")))


def write_summary(path, evaluator_input):
    with h5py.File(path, "w") as summary:
        summary.attrs["format_version"] = evaluate.TRIAL_SUMMARY_FORMAT_VERSION
        evaluate.save_evaluator_input(summary, evaluator_input)
        summary.attrs["total_deaths"] = np.int64(evaluator_input.deaths)
        summary.attrs["mortality_rate"] = evaluator_input.deaths / evaluator_input.population
        summary.attrs["morbidity_rate"] = evaluator_input.ever_infected / evaluator_input.population
    with open(path, "rb") as written:
        os.fsync(written.fileno())


def clean_run(run_dir):
    """Replace the run's events file with a checked Trial summary. Returns a line saying what was done."""
    events_path = run_dir / evaluate.EVENTS_FILE
    summary_path = run_dir / evaluate.TRIAL_SUMMARY_FILE
    temporary_path = run_dir / TEMPORARY_SUMMARY_FILE
    if not events_path.is_file():
        if summary_path.is_file():
            return f"{run_dir}: already cleaned up ({evaluate.TRIAL_SUMMARY_FILE} only)"
        raise evaluate.OutputError(f"nothing to clean up: neither {evaluate.EVENTS_FILE} nor "
                                   f"{evaluate.TRIAL_SUMMARY_FILE} in {run_dir}")
    built = evaluate.read_events(run_dir)
    try:
        write_summary(temporary_path, built)
        if not same_input(evaluate.load_evaluator_input(temporary_path), built):
            raise CleanupError(f"{temporary_path}: reread Evaluator input differs from the one built")
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    os.replace(temporary_path, summary_path)
    events_bytes = events_path.stat().st_size
    events_path.unlink()
    return (f"{run_dir}: {evaluate.EVENTS_FILE} ({events_bytes:,} bytes) replaced by "
            f"{evaluate.TRIAL_SUMMARY_FILE} ({summary_path.stat().st_size:,} bytes, {built.deaths:,} deaths)")


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trial-dir", required=True, type=Path, help="Trial dir holding the run dir")
    parser.add_argument("--run-id", default="run", help="run dir inside the Trial dir (disease_sim --run-id)")
    return parser.parse_args(argv)


def main(argv=None):
    settings = parse_arguments(argv)
    try:
        print(clean_run(settings.trial_dir / settings.run_id))
    except (evaluate.OutputError, CleanupError, OSError) as error:
        print(f"cleanup.py: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
