"""Plague Evaluator: score one Trial's JUNE2 run of the Medieval world against the plague Targets.

Run as:
    python evaluate.py --trial-dir TRIAL_DIR --data DATA_DIR --out RESULT_PATH [scoring settings]

Reads TRIAL_DIR/<run id>/simulation_events.h5 and the run's config snapshot
TRIAL_DIR/<run id>/configs/simulation.yaml (JUNE2 `--runs-dir TRIAL_DIR --run-id <run id>`).
Scores four Data sources on the deviance scale, combines them with core `combine` and the
Shares, and writes the result with core `write_result`. Missing or malformed output, or a
non-finite loss, writes a failed result and exits 1.

Spec: docs/cost-method-prd.md (requirement n is "E n" below). All of the Evaluator lives in this
one file: the core's Evaluator id hashes the evaluate command and this script's bytes only, so a
change to scoring code anywhere else would not change the id. Every scoring setting is a flag
(E 25); the defaults are the PRD's.

Tracer state: Priest deaths and Court rolls are stubs (deviance 0, one observation per Target
row, Day-0 shift 0) until their scorers are built.
"""

import argparse
import csv
import datetime
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import h5py
import numpy as np
import yaml

from june_fit.loss import combine, write_failure, write_result

PRIEST_DEATHS = "priest_deaths"
COURT_ROLLS = "court_rolls"
MORTALITY_RATE = "mortality_rate"
MORBIDITY_RATE = "morbidity_rate"
SOURCES = (PRIEST_DEATHS, COURT_ROLLS, MORTALITY_RATE, MORBIDITY_RATE)
STUB_SOURCES = (PRIEST_DEATHS, COURT_ROLLS)

PRIEST_DEATH_TARGETS_FILE = "priest-death-targets.csv"
COURT_ROLL_TARGETS_FILE = "court-roll-targets.csv"
EVENTS_FILE = "simulation_events.h5"
RUN_CONFIG_FILE = Path("configs") / "simulation.yaml"


class OutputError(ValueError):
    """The Trial's run output is missing or malformed: a Model failure."""


# Output reader: the only part that knows the JUNE2 `a5fe82d` slim events layout (E 10–12).


@dataclass(frozen=True)
class SimulatedRun:
    """What the Evaluator needs from one run. Death times are days from start_date."""

    start_date: datetime.date
    population: int
    ever_infected: int
    death_times: np.ndarray
    death_geo_unit_ids: np.ndarray

    @property
    def deaths(self):
        return len(self.death_times)


def read_start_date(config_path):
    """Run start date from the run's config snapshot (`time.start_date`)."""
    if not config_path.is_file():
        raise OutputError(f"run config not found: {config_path}")
    try:
        with open(config_path) as config_file:
            start = yaml.safe_load(config_file)["time"]["start_date"]
        return datetime.date.fromisoformat(str(start))
    except (yaml.YAMLError, KeyError, TypeError, ValueError) as error:
        raise OutputError(f"{config_path}: no valid time.start_date ({error})") from None


def read_fields(events, path, fields):
    try:
        return events[path].fields(fields)[:]
    except (KeyError, ValueError) as error:
        raise OutputError(f"{EVENTS_FILE}: cannot read {fields} from /{path} ({error})") from None


def home_geo_unit_ids(person_ids, people):
    """Home geo unit id of each person, from /lookups/people (not is_dead or death_time: stale, E 11)."""
    if person_ids.size == 0:
        return np.empty(0, dtype=people["geo_unit_id"].dtype)
    order = np.argsort(people["person_id"], kind="stable")
    sorted_ids = people["person_id"][order]
    positions = np.minimum(np.searchsorted(sorted_ids, person_ids), max(len(sorted_ids) - 1, 0))
    if len(sorted_ids) == 0 or not np.array_equal(sorted_ids[positions], person_ids):
        raise OutputError(f"{EVENTS_FILE}: a dead person is missing from /lookups/people")
    return people["geo_unit_id"][order[positions]]


def read_run(run_dir):
    """Read a run dir into a SimulatedRun; OutputError if anything is missing or malformed."""
    start_date = read_start_date(run_dir / RUN_CONFIG_FILE)
    events_path = run_dir / EVENTS_FILE
    if not events_path.is_file():
        raise OutputError(f"run output not found: {events_path}")
    try:
        events = h5py.File(events_path, "r")
    except OSError as error:
        raise OutputError(f"{events_path}: not a readable HDF5 file ({error})") from None
    with events:
        deaths = read_fields(events, "events/deaths", ["person_id", "time"])
        infected_ids = read_fields(events, "events/infections", ["person_id"])
        people = read_fields(events, "lookups/people", ["person_id", "geo_unit_id"])
        population = read_fields(events, "lookups/population_summary", ["person_id"]).size
    if population == 0:
        raise OutputError(f"{EVENTS_FILE}: /lookups/population_summary is empty")
    death_times = deaths["time"].astype(float)
    if not np.all(np.isfinite(death_times)) or np.any(death_times < 0):
        raise OutputError(f"{EVENTS_FILE}: death times must be finite and not negative")
    if np.unique(deaths["person_id"]).size != deaths.size:
        raise OutputError(f"{EVENTS_FILE}: a person dies more than once")
    return SimulatedRun(
        start_date=start_date,
        population=int(population),
        ever_infected=int(np.unique(infected_ids).size),
        death_times=death_times,
        death_geo_unit_ids=home_geo_unit_ids(deaths["person_id"], people),
    )


# Rate scorer (E 19–20).


def rate_deviance(simulated, target, sd):
    """Gaussian deviance ((simulated − target) / sd)² of a single-rate Target."""
    if not sd > 0:
        raise ValueError(f"rate sd must be positive, got {sd}")
    with np.errstate(over="ignore"):
        return float(np.square((np.float64(simulated) - target) / sd))


# Targets.


def count_rows(path):
    """Data rows of a Target CSV; preparation guarantees at least one."""
    with open(path, newline="") as target_file:
        rows = sum(1 for _ in csv.DictReader(target_file))
    if rows == 0:
        raise ValueError(f"{path}: no Targets")
    return rows


# Combining (E 22–24, 28).


def source_terms(deviances, observation_counts, shares):
    """Per source: raw deviance, observation count, Share and weighted contribution to the loss."""
    observation_total = sum(observation_counts.values())
    return {
        source: {
            "deviance": float(deviances[source]),
            "observation_count": int(observation_counts[source]),
            "share": float(shares[source]),
            "weighted_contribution": float(
                shares[source] * observation_total / observation_counts[source] * deviances[source]
            ),
        }
        for source in SOURCES
    }


def evaluate(trial_dir, data_dir, settings):
    """Score a Trial; return (loss, terms, diagnostics). Raises OutputError on bad run output."""
    run = read_run(trial_dir / settings.run_id)
    mortality = run.deaths / run.population
    morbidity = run.ever_infected / run.population
    deviances = {
        PRIEST_DEATHS: 0.0,
        COURT_ROLLS: 0.0,
        MORTALITY_RATE: rate_deviance(mortality, settings.mortality_target, settings.mortality_sd),
        MORBIDITY_RATE: rate_deviance(morbidity, settings.morbidity_target, settings.morbidity_sd),
    }
    observation_counts = {
        PRIEST_DEATHS: count_rows(data_dir / PRIEST_DEATH_TARGETS_FILE),
        COURT_ROLLS: count_rows(data_dir / COURT_ROLL_TARGETS_FILE),
        MORTALITY_RATE: 1,
        MORBIDITY_RATE: 1,
    }
    shares = {
        PRIEST_DEATHS: settings.share_priest_deaths,
        COURT_ROLLS: settings.share_court_rolls,
        MORTALITY_RATE: settings.share_mortality_rate,
        MORBIDITY_RATE: settings.share_morbidity_rate,
    }
    with np.errstate(over="ignore", invalid="ignore"):
        loss = combine(deviances, observation_counts, shares)
    terms = {"day0_shift": 0, "sources": source_terms(deviances, observation_counts, shares)}
    diagnostics = {
        "run_start_date": run.start_date.isoformat(),
        "data_cut_off": settings.data_cut_off.isoformat(),
        "population": run.population,
        "simulated_deaths": run.deaths,
        "ever_infected": run.ever_infected,
        "simulated_mortality_rate": mortality,
        "simulated_morbidity_rate": morbidity,
        "stub_sources": list(STUB_SOURCES),
    }
    return loss, terms, diagnostics


# CLI entry (E 13, 25, 31).


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0], formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    paths = parser.add_argument_group("core interface")
    paths.add_argument("--trial-dir", required=True, type=Path, help="Trial dir holding the run dir")
    paths.add_argument("--data", required=True, type=Path, help="dir holding the prepared Target files")
    paths.add_argument("--out", required=True, type=Path, help="where to write the result (fit.yaml's {result_path})")
    paths.add_argument("--run-id", default="run", help="run dir inside the Trial dir (disease_sim --run-id)")

    shares = parser.add_argument_group("Shares (E 23)")
    shares.add_argument("--share-priest-deaths", type=float, default=0.5)
    shares.add_argument("--share-court-rolls", type=float, default=0.5)
    shares.add_argument("--share-mortality-rate", type=float, default=0.0)
    shares.add_argument("--share-morbidity-rate", type=float, default=0.0)

    priests = parser.add_argument_group("Priest deaths (E 14–16); defaults: data/lag-kernel-parameters.json")
    priests.add_argument("--background-floor", type=float, default=0.01, help="ε, Background floor share")
    priests.add_argument("--institution-kernel-sigma", type=float, default=0.935, help="lognormal σ")
    priests.add_argument("--institution-kernel-scale", type=float, default=23.05, help="lognormal scale, days")
    priests.add_argument("--presentation-kernel-sigma", type=float, default=1.819, help="lognormal σ")
    priests.add_argument("--presentation-kernel-scale", type=float, default=5.0, help="lognormal scale, days")
    priests.add_argument("--death-kernel-sd", type=float, default=1.0, help="normal sd, days")

    courts = parser.add_argument_group("Court rolls (E 17–18a)")
    courts.add_argument("--tenant-fraction", type=float, default=0.18)
    courts.add_argument("--expected-count-floor", type=float, default=0.01, help="μ floor")
    courts.add_argument("--taper-midpoint", type=float, default=21.0, help="Lost-court taper m, days")
    courts.add_argument("--taper-width", type=float, default=5.0, help="Lost-court taper s, days")

    rates = parser.add_argument_group("Overall rates (E 19)")
    rates.add_argument("--mortality-target", type=float, default=0.5)
    rates.add_argument("--mortality-sd", type=float, default=0.1)
    rates.add_argument("--morbidity-target", type=float, default=0.7)
    rates.add_argument("--morbidity-sd", type=float, default=0.1)

    shift = parser.add_argument_group("Day-0 shift and Data cut-off (E 21, 26)")
    shift.add_argument("--shift-min", type=int, default=-30, help="days")
    shift.add_argument("--shift-max", type=int, default=120, help="days")
    shift.add_argument(
        "--data-cut-off", type=datetime.date.fromisoformat, default=datetime.date(1350, 1, 30),
        help="last date scored: run end plus --shift-min",
    )
    return parser.parse_args(argv)


def main(argv=None):
    settings = parse_arguments(argv)
    try:
        loss, terms, diagnostics = evaluate(settings.trial_dir, settings.data, settings)
        if not math.isfinite(loss):
            raise OutputError(f"loss is not finite ({loss}); terms {terms}")
    except OutputError as error:
        write_failure(settings.out, str(error))
        print(f"evaluate.py: {error}", file=sys.stderr)
        return 1
    write_result(settings.out, loss, terms=terms, diagnostics=diagnostics)
    return 0


if __name__ == "__main__":
    sys.exit(main())
