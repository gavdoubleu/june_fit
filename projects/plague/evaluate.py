"""Plague Evaluator: score one Trial's JUNE2 run of the Medieval world against the plague Targets.

Run as:
    python evaluate.py --trial-dir TRIAL_DIR --data DATA_DIR --out RESULT_PATH [scoring settings]

Reads the run's Evaluator input from TRIAL_DIR/<run id>/simulation_events.h5 and the run's config
snapshot TRIAL_DIR/<run id>/configs/simulation.yaml (JUNE2 `--runs-dir TRIAL_DIR --run-id <run id>`),
or, once Cleanup (cleanup.py) has deleted the events file, from TRIAL_DIR/<run id>/trial_summary.h5.
Scores four Data sources on the deviance scale, combines them with core `combine` and the
Shares, and writes the result with core `write_result`. Missing or malformed output, or a
non-finite loss, writes a failed result and exits 1.

Spec: docs/cost-method-prd.md (requirement n is "E n" below). All of the Evaluator lives in this
one file: the core's Evaluator id hashes the evaluate command and this script's bytes only, so a
change to scoring code anywhere else would not change the id. Every scoring setting is a flag
(E 25); the defaults are the PRD's.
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
from scipy import stats

from june_fit.loss import combine, write_failure, write_result

PRIEST_DEATHS = "priest_deaths"
COURT_ROLLS = "court_rolls"
MORTALITY_RATE = "mortality_rate"
MORBIDITY_RATE = "morbidity_rate"
SOURCES = (PRIEST_DEATHS, COURT_ROLLS, MORTALITY_RATE, MORBIDITY_RATE)

PRIEST_DEATH_TARGETS_FILE = "priest-death-targets.csv"
COURT_ROLL_TARGETS_FILE = "court-roll-targets.csv"
TARGET_REGIONS_FILE = "target-regions.csv"
REFERENCE_TYPES = ("institution", "presentation", "death")
EXACT, INTERVAL, LOWER_BOUND = "exact", "interval", "lower_bound"
COURT_KINDS = (EXACT, INTERVAL, LOWER_BOUND)
MANOR_BASE_SEPARATOR = ";"

# Losses within this relative distance of the best count as tied (E 27).
SHIFT_TIE_TOLERANCE = 1e-9
# Largest lag matrix built at once when summing kernels, in elements.
KERNEL_CHUNK_ELEMENTS = 4_000_000
EVENTS_FILE = "simulation_events.h5"
RUN_CONFIG_FILE = Path("configs") / "simulation.yaml"
# Trial summary written by cleanup.py. Its Evaluator input part is laid out here, so a change to it
# changes the Evaluator id; the version is the one this script writes and the only one it reads.
TRIAL_SUMMARY_FILE = "trial_summary.h5"
TRIAL_SUMMARY_FORMAT_VERSION = 1


class OutputError(ValueError):
    """The Trial's run output is missing or malformed: a Model failure."""


# Evaluator input: the only part that knows the JUNE2 `a5fe82d` slim events layout (E 10–12) and the
# Trial summary layout.


@dataclass(frozen=True)
class EvaluatorInput:
    """What the Evaluator scores from one run. Death times are days from start_date."""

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


def read_event_fields(events, name, fields):
    """Fields of /events/<name>; no rows if the dataset is absent, as JUNE2 writes one only when some rank
    recorded such an event. A file without the /events group is malformed."""
    if "events" not in events:
        raise OutputError(f"{EVENTS_FILE}: no /events group")
    if name not in events["events"]:
        dtype = np.dtype([(field, np.float64 if field == "time" else np.int64) for field in fields])
        return np.empty(0, dtype=dtype)
    return read_fields(events, f"events/{name}", fields)


def home_geo_unit_ids(person_ids, people):
    """Home geo unit id of each person, from /lookups/people (not is_dead or death_time: stale, E 11)."""
    if person_ids.size == 0:
        return np.empty(0, dtype=np.int32 if people is None else people["geo_unit_id"].dtype)
    order = np.argsort(people["person_id"], kind="stable")
    sorted_ids = people["person_id"][order]
    positions = np.minimum(np.searchsorted(sorted_ids, person_ids), max(len(sorted_ids) - 1, 0))
    if len(sorted_ids) == 0 or not np.array_equal(sorted_ids[positions], person_ids):
        raise OutputError(f"{EVENTS_FILE}: a dead person is missing from /lookups/people")
    return people["geo_unit_id"][order[positions]]


def checked(evaluator_input, source):
    """The Evaluator input, after the checks every source must pass."""
    if evaluator_input.population <= 0:
        raise OutputError(f"{source}: population is {evaluator_input.population}")
    times = evaluator_input.death_times
    if not np.all(np.isfinite(times)) or np.any(times < 0):
        raise OutputError(f"{source}: death times must be finite and not negative")
    if len(evaluator_input.death_geo_unit_ids) != len(times):
        raise OutputError(f"{source}: {len(times)} death times but {len(evaluator_input.death_geo_unit_ids)} Regions")
    return evaluator_input


def read_events(run_dir):
    """Evaluator input from the run's events file and config snapshot; OutputError if missing or malformed."""
    start_date = read_start_date(run_dir / RUN_CONFIG_FILE)
    events_path = run_dir / EVENTS_FILE
    if not events_path.is_file():
        raise OutputError(f"run output not found: {events_path}")
    try:
        events = h5py.File(events_path, "r")
    except OSError as error:
        raise OutputError(f"{events_path}: not a readable HDF5 file ({error})") from None
    with events:
        deaths = read_event_fields(events, "deaths", ["person_id", "time"])
        infected_ids = read_event_fields(events, "infections", ["person_id"])
        # /lookups/people lists only people in some event, so JUNE2 leaves it out of a run with none.
        people = read_fields(events, "lookups/people", ["person_id", "geo_unit_id"]) if deaths.size else None
        population = read_fields(events, "lookups/population_summary", ["person_id"]).size
    if population == 0:
        raise OutputError(f"{EVENTS_FILE}: /lookups/population_summary is empty")
    if np.unique(deaths["person_id"]).size != deaths.size:
        raise OutputError(f"{EVENTS_FILE}: a person dies more than once")
    return checked(EvaluatorInput(
        start_date=start_date,
        population=int(population),
        ever_infected=int(np.unique(infected_ids).size),
        death_times=deaths["time"].astype(float),
        death_geo_unit_ids=home_geo_unit_ids(deaths["person_id"], people),
    ), EVENTS_FILE)


def save_evaluator_input(summary, evaluator_input):
    """Write the Evaluator input into an open Trial summary (h5py File or Group), datasets gzipped."""
    summary.attrs["start_date"] = evaluator_input.start_date.isoformat()
    summary.attrs["population"] = np.int64(evaluator_input.population)
    summary.attrs["ever_infected"] = np.int64(evaluator_input.ever_infected)
    for name in ("death_times", "death_geo_unit_ids"):
        # maxshape makes the dataset chunked, which gzip needs, even when there are no deaths.
        summary.create_dataset(name, data=getattr(evaluator_input, name), maxshape=(None,),
                               compression="gzip", compression_opts=6, shuffle=True)


def load_evaluator_input(summary_path):
    """Evaluator input from a Trial summary; OutputError if unreadable or of a format version not read here."""
    try:
        summary = h5py.File(summary_path, "r")
    except OSError as error:
        raise OutputError(f"{summary_path}: not a readable HDF5 file ({error})") from None
    with summary:
        version = summary.attrs.get("format_version")
        if version != TRIAL_SUMMARY_FORMAT_VERSION:
            raise OutputError(f"{summary_path}: Trial summary format version {version} is not "
                              f"{TRIAL_SUMMARY_FORMAT_VERSION}, the one this Evaluator reads")
        try:
            evaluator_input = EvaluatorInput(
                start_date=datetime.date.fromisoformat(str(summary.attrs["start_date"])),
                population=int(summary.attrs["population"]),
                ever_infected=int(summary.attrs["ever_infected"]),
                death_times=summary["death_times"][:],
                death_geo_unit_ids=summary["death_geo_unit_ids"][:],
            )
        except (KeyError, TypeError, ValueError) as error:
            raise OutputError(f"{summary_path}: malformed Trial summary ({error})") from None
    return checked(evaluator_input, TRIAL_SUMMARY_FILE)


def read_run(run_dir):
    """Evaluator input from the events file if it is there, else the Trial summary, else OutputError."""
    if (run_dir / EVENTS_FILE).is_file():
        return read_events(run_dir)
    if (run_dir / TRIAL_SUMMARY_FILE).is_file():
        return load_evaluator_input(run_dir / TRIAL_SUMMARY_FILE)
    raise OutputError(f"run output not found: neither {EVENTS_FILE} nor {TRIAL_SUMMARY_FILE} in {run_dir}")


def death_times_by_region(run):
    """Simulated death times (days from start_date) keyed by home geo unit id."""
    order = np.argsort(run.death_geo_unit_ids, kind="stable")
    regions, first = np.unique(run.death_geo_unit_ids[order], return_index=True)
    groups = np.split(run.death_times[order], first[1:])
    return {int(region): times for region, times in zip(regions, groups)}


def days_from_start(date_text, start_date):
    return (datetime.date.fromisoformat(date_text) - start_date).days


# Lag kernels (E 15).


def lag_kernels(settings):
    """Lag kernel per reference type: density of (recorded date − death date) in days."""
    for name in ["institution_kernel_sigma", "institution_kernel_scale", "presentation_kernel_sigma",
                 "presentation_kernel_scale", "death_kernel_sd"]:
        if not getattr(settings, name) > 0:
            raise ValueError(f"{name} must be positive, got {getattr(settings, name)}")
    return {
        "institution": stats.lognorm(settings.institution_kernel_sigma, scale=settings.institution_kernel_scale),
        "presentation": stats.lognorm(settings.presentation_kernel_sigma, scale=settings.presentation_kernel_scale),
        "death": stats.norm(0.0, settings.death_kernel_sd),
    }


def mean_kernel_density(kernel, lags_to_death, death_times):
    """(1/N) Σᵢ k(u − tᵢ) at each u in lags_to_death, chunked over the death times."""
    totals = np.zeros(len(lags_to_death))
    chunk = max(1, KERNEL_CHUNK_ELEMENTS // max(1, len(lags_to_death)))
    for start in range(0, len(death_times), chunk):
        block = death_times[start:start + chunk]
        totals += kernel.pdf(lags_to_death[:, None] - block[None, :]).sum(axis=1)
    return totals / len(death_times)


# Priest-death scorer (E 14, 16, 21).


@dataclass(frozen=True)
class PriestDeaths:
    """Priest-death Targets: home geo unit id, reference type and raw reference date as days from run start."""

    regions: np.ndarray
    reference_types: np.ndarray
    reference_days: np.ndarray

    def __len__(self):
        return len(self.reference_days)

    def subset(self, mask):
        return PriestDeaths(self.regions[mask], self.reference_types[mask], self.reference_days[mask])


def read_target_regions(data_dir):
    """Region name to geo unit id, from the Target preparation's region table."""
    with open(data_dir / TARGET_REGIONS_FILE, newline="") as regions_file:
        return {row["region_name"]: int(row["geo_unit_id"]) for row in csv.DictReader(regions_file)}


def read_region_counties(data_dir):
    """Region name to county (the world's name for the Region's parent unit), from the region table."""
    with open(data_dir / TARGET_REGIONS_FILE, newline="") as regions_file:
        return {row["region_name"]: row["county"] for row in csv.DictReader(regions_file)}


def read_priest_deaths(data_dir, start_date):
    """All Priest-death Targets, dated in days from start_date (medieval dates: no pandas timestamps)."""
    region_ids = read_target_regions(data_dir)
    path = data_dir / PRIEST_DEATH_TARGETS_FILE
    with open(path, newline="") as target_file:
        rows = list(csv.DictReader(target_file))
    if not rows:
        raise ValueError(f"{path}: no Targets")
    unknown_types = {row["reference_type"] for row in rows} - set(REFERENCE_TYPES)
    if unknown_types:
        raise ValueError(f"{path}: unknown reference types {sorted(unknown_types)}")
    unknown_regions = {row["region_name"] for row in rows} - set(region_ids)
    if unknown_regions:
        raise ValueError(f"{path}: Regions missing from {TARGET_REGIONS_FILE}: {sorted(unknown_regions)[:5]}")
    return PriestDeaths(
        regions=np.array([region_ids[row["region_name"]] for row in rows]),
        reference_types=np.array([row["reference_type"] for row in rows]),
        reference_days=np.array([days_from_start(row["reference_date"], start_date) for row in rows]),
    )


def scoring_window_days(start_date, data_cut_off):
    """L: days in the scoring window [run start, Data cut-off], both ends included."""
    window_days = (data_cut_off - start_date).days + 1
    if window_days < 1:
        raise ValueError(f"Data cut-off {data_cut_off} is before the run start {start_date}")
    return window_days


def priest_deaths_in_window(priest_deaths, window_days):
    """(kept, count before run start, count past Data cut-off) (E 21)."""
    before = priest_deaths.reference_days < 0
    after = priest_deaths.reference_days >= window_days
    return priest_deaths.subset(~before & ~after), int(before.sum()), int(after.sum())


@dataclass(frozen=True)
class PriestDeathScores:
    """Priest-death deviance at each shift tried, and counts for diagnostics."""

    deviance_by_shift: np.ndarray
    at_floor_by_shift: np.ndarray
    regions_without_deaths: int


def score_priest_deaths(priest_deaths, deaths_by_region, kernels, background_floor, window_days, shifts):
    """Σ −2 log f(r) at each shift, f(r) = (1 − ε)(1/N)Σᵢ k(r − shift − tᵢ) + ε/L (E 14, 16).

    Kernel sums are taken once per Region and reference type, at every distinct lag the shifts need (E 32).
    A Priest death is "at the floor" where the kernel part of f is below the floor part ε/L.
    """
    if not 0 < background_floor <= 1:
        raise ValueError(f"Background floor ε must be in (0, 1], got {background_floor}")
    shifts = np.asarray(shifts)
    kernel_density = np.zeros((len(priest_deaths), len(shifts)))
    empty = np.empty(0)
    for region in np.unique(priest_deaths.regions):
        death_times = deaths_by_region.get(int(region), empty)
        if death_times.size == 0:
            continue
        for reference_type in REFERENCE_TYPES:
            rows = np.flatnonzero((priest_deaths.regions == region) & (priest_deaths.reference_types == reference_type))
            if rows.size == 0:
                continue
            lags_to_start = priest_deaths.reference_days[rows][:, None] - shifts[None, :]
            distinct_lags, positions = np.unique(lags_to_start, return_inverse=True)
            densities = mean_kernel_density(kernels[reference_type], distinct_lags.astype(float), death_times)
            kernel_density[rows] = densities[positions].reshape(lags_to_start.shape)
    regions_with_deaths = [int(region) for region in deaths_by_region if deaths_by_region[region].size]
    regions_without_deaths = np.setdiff1d(np.unique(priest_deaths.regions), regions_with_deaths).size
    kernel_part = (1 - background_floor) * kernel_density
    floor_part = background_floor / window_days
    return PriestDeathScores(
        deviance_by_shift=-2 * np.log(kernel_part + floor_part).sum(axis=0),
        at_floor_by_shift=(kernel_part < floor_part).sum(axis=0),
        regions_without_deaths=int(regions_without_deaths),
    )


# Court-roll scorer (E 17, 18, 18a, 21).


@dataclass(frozen=True)
class CourtRolls:
    """Court-roll Targets, days from run start: window (start_days, end_days], start −inf where open.

    manor_bases holds each Target's Manor base: the geo unit ids whose simulated deaths it counts.
    counties holds the county of each Target's matched Region (the first of its Manor base).
    """

    manor_bases: tuple
    start_days: np.ndarray
    end_days: np.ndarray
    recorded_deaths: np.ndarray
    kinds: np.ndarray
    counties: np.ndarray

    def __len__(self):
        return len(self.end_days)

    def subset(self, mask):
        return CourtRolls(
            tuple(base for base, keep in zip(self.manor_bases, mask) if keep), self.start_days[mask],
            self.end_days[mask], self.recorded_deaths[mask], self.kinds[mask], self.counties[mask])


def read_court_rolls(data_dir, start_date):
    """All Court-roll Targets, dated in days from start_date."""
    region_ids, region_counties = read_target_regions(data_dir), read_region_counties(data_dir)
    path = data_dir / COURT_ROLL_TARGETS_FILE
    with open(path, newline="") as target_file:
        rows = list(csv.DictReader(target_file))
    if not rows:
        raise ValueError(f"{path}: no Targets")
    unknown_kinds = {row["kind"] for row in rows} - set(COURT_KINDS)
    if unknown_kinds:
        raise ValueError(f"{path}: unknown court kinds {sorted(unknown_kinds)}")
    bases = [row["region_names"].split(MANOR_BASE_SEPARATOR) for row in rows]
    unknown_regions = {name for base in bases for name in base} - set(region_ids)
    if unknown_regions:
        raise ValueError(f"{path}: Regions missing from {TARGET_REGIONS_FILE}: {sorted(unknown_regions)[:5]}")
    return CourtRolls(
        manor_bases=tuple(np.array([region_ids[name] for name in base]) for base in bases),
        start_days=np.array([
            days_from_start(row["window_start_exclusive"], start_date) if row["window_start_exclusive"] else -np.inf
            for row in rows], dtype=float),
        end_days=np.array([days_from_start(row["window_end_inclusive"], start_date) for row in rows]),
        recorded_deaths=np.array([int(row["recorded_deaths"]) for row in rows]),
        kinds=np.array([row["kind"] for row in rows]),
        counties=np.array([region_counties[base[0]] for base in bases]),
    )


def court_rolls_outside_excluded_counties(court_rolls, excluded_counties):
    """(kept, count left out): Court rolls whose matched Region is not in an Excluded county (E 21b)."""
    excluded = np.isin(court_rolls.counties, list(excluded_counties))
    return court_rolls.subset(~excluded), int(excluded.sum())


def court_rolls_in_window(court_rolls, window_days):
    """(kept, count ending before run start, count ending past Data cut-off) (E 21)."""
    before = court_rolls.end_days < 0
    after = court_rolls.end_days >= window_days
    return court_rolls.subset(~before & ~after), int(before.sum()), int(after.sum())


def lost_court_taper(ages, midpoint, width):
    """w(a) = 1 / (1 + exp((a − m) / s)): share of a death a days before the court surely in its count (E 18a)."""
    return stats.logistic.sf(ages, loc=midpoint, scale=width)


@dataclass(frozen=True)
class CourtRollScores:
    """Court-roll deviance at each shift tried, and Tenant fraction × simulated deaths in the windows (E 29)."""

    deviance_by_shift: np.ndarray
    implied_deaths_by_shift: np.ndarray


def score_court_rolls(court_rolls, deaths_by_region, tenant_fraction, expected_count_floor, taper_midpoint,
                      taper_width, shifts):
    """Court-roll deviance at each shift (E 17, 18, 18a).

    A simulated death at time t falls on day ⌊t⌋ + shift; a window (start, end] counts the Manor base's deaths
    on days in it. μ = Tenant fraction × that count, floored. Exact: Poisson deviance (core formula).
    Lower bound: −2 log P(Y ≥ y | μ). Interval: lower bound plus −2 log P(Y ≤ y | μ_taper), μ_taper the
    Tenant fraction × Σ Lost-court taper weights of the window's deaths at age end − day.
    """
    if not 0 < tenant_fraction <= 1:
        raise ValueError(f"Tenant fraction must be in (0, 1], got {tenant_fraction}")
    if not expected_count_floor > 0:
        raise ValueError(f"expected count floor must be positive, got {expected_count_floor}")
    if not taper_width > 0:
        raise ValueError(f"taper width must be positive, got {taper_width}")
    unknown_kinds = set(court_rolls.kinds) - set(COURT_KINDS)
    if unknown_kinds:
        raise ValueError(f"unknown court kinds {sorted(unknown_kinds)}")
    shifts = np.asarray(shifts)
    empty = np.empty(0)
    simulated_in_window = np.zeros((len(court_rolls), len(shifts)))
    tapered_in_window = np.zeros((len(court_rolls), len(shifts)))
    for row, base in enumerate(court_rolls.manor_bases):
        death_days = np.sort(np.floor(np.concatenate(
            [deaths_by_region.get(int(region), empty) for region in base])))
        if death_days.size == 0:
            continue
        start, end = court_rolls.start_days[row], court_rolls.end_days[row]
        simulated_in_window[row] = (np.searchsorted(death_days, end - shifts, side="right")
                                    - np.searchsorted(death_days, start - shifts, side="right"))
        if court_rolls.kinds[row] == INTERVAL:
            days = death_days[:, None] + shifts[None, :]
            in_window = (days > start) & (days <= end)
            weights = lost_court_taper(end - days, taper_midpoint, taper_width)
            tapered_in_window[row] = np.where(in_window, weights, 0.0).sum(axis=0)
    expected = np.maximum(tenant_fraction * simulated_in_window, expected_count_floor)
    expected_tapered = np.maximum(tenant_fraction * tapered_in_window, expected_count_floor)
    recorded = court_rolls.recorded_deaths[:, None].astype(float)
    exact = (court_rolls.kinds == EXACT)[:, None]
    bounded_below = np.isin(court_rolls.kinds, [INTERVAL, LOWER_BOUND])[:, None]
    capped_above = (court_rolls.kinds == INTERVAL)[:, None]

    with np.errstate(divide="ignore"):
        log_ratio = np.where(recorded > 0, recorded * np.log(np.maximum(recorded, 1) / expected), 0.0)
    exact_deviance = 2 * (log_ratio - (recorded - expected))
    lower_deviance = -2 * stats.poisson.logsf(recorded - 1, expected)
    upper_deviance = -2 * stats.poisson.logcdf(recorded, expected_tapered)
    deviance = (np.where(exact, exact_deviance, 0.0) + np.where(bounded_below, lower_deviance, 0.0)
                + np.where(capped_above, upper_deviance, 0.0))
    return CourtRollScores(
        deviance_by_shift=deviance.sum(axis=0),
        implied_deaths_by_shift=tenant_fraction * simulated_in_window.sum(axis=0),
    )


# Shift search (E 26–27, 30).


def choose_shift(shifts, losses):
    """(index, at range edge) of the lowest loss; ties go to the shift closest to 0, then the earlier one."""
    shifts, losses = np.asarray(shifts), np.asarray(losses, dtype=float)
    best = losses.min()
    tied = np.flatnonzero(losses <= best + SHIFT_TIE_TOLERANCE * max(1.0, abs(best)))
    index = int(min(tied, key=lambda position: (abs(shifts[position]), shifts[position])))
    return index, bool(shifts[index] in (shifts.min(), shifts.max()))


# Rate scorer (E 19–20).


def rate_deviance(simulated, target, sd):
    """Gaussian deviance ((simulated − target) / sd)² of a single-rate Target."""
    if not sd > 0:
        raise ValueError(f"rate sd must be positive, got {sd}")
    with np.errstate(over="ignore"):
        return float(np.square((np.float64(simulated) - target) / sd))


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


def checked_excluded_counties(excluded_counties, data_dir):
    """The Excluded counties as a set; each must be the county of some Target Region, so a misspelling fails."""
    excluded = set(excluded_counties)
    known = set(read_region_counties(data_dir).values())
    unknown = excluded - known
    if unknown:
        raise ValueError(f"unknown Excluded counties {sorted(unknown)}; Target Regions lie in {sorted(known)}")
    return excluded


def evaluate(trial_dir, data_dir, settings):
    """Score a Trial; return (loss, terms, diagnostics). Raises OutputError on bad run output."""
    run = read_run(trial_dir / settings.run_id)
    shifts = np.arange(settings.shift_min, settings.shift_max + 1)
    window_days = scoring_window_days(run.start_date, settings.data_cut_off)
    excluded_counties = checked_excluded_counties(settings.excluded_counties, data_dir)
    priest_deaths, priests_before_start, priests_after_cut_off = priest_deaths_in_window(
        read_priest_deaths(data_dir, run.start_date), window_days)
    if len(priest_deaths) == 0:
        raise ValueError(f"no Priest deaths dated in [{run.start_date}, {settings.data_cut_off}]")
    deaths_by_region = death_times_by_region(run)
    priest_scores = score_priest_deaths(
        priest_deaths, deaths_by_region, lag_kernels(settings), settings.background_floor, window_days,
        shifts)
    court_rolls, courts_in_excluded_counties = court_rolls_outside_excluded_counties(
        read_court_rolls(data_dir, run.start_date), excluded_counties)
    court_rolls, courts_before_start, courts_after_cut_off = court_rolls_in_window(court_rolls, window_days)
    if len(court_rolls) == 0:
        raise ValueError(f"no Court roll windows ending in [{run.start_date}, {settings.data_cut_off}]")
    court_scores = score_court_rolls(
        court_rolls, deaths_by_region, settings.tenant_fraction, settings.expected_count_floor,
        settings.taper_midpoint, settings.taper_width, shifts)

    mortality = run.deaths / run.population
    morbidity = run.ever_infected / run.population
    rate_deviances = {
        MORTALITY_RATE: rate_deviance(mortality, settings.mortality_target, settings.mortality_sd),
        MORBIDITY_RATE: rate_deviance(morbidity, settings.morbidity_target, settings.morbidity_sd),
    }
    observation_counts = {
        PRIEST_DEATHS: len(priest_deaths),
        COURT_ROLLS: len(court_rolls),
        MORTALITY_RATE: 1,
        MORBIDITY_RATE: 1,
    }
    shares = {
        PRIEST_DEATHS: settings.share_priest_deaths,
        COURT_ROLLS: settings.share_court_rolls,
        MORTALITY_RATE: settings.share_mortality_rate,
        MORBIDITY_RATE: settings.share_morbidity_rate,
    }

    def deviances_at(position):
        return {PRIEST_DEATHS: priest_scores.deviance_by_shift[position],
                COURT_ROLLS: court_scores.deviance_by_shift[position], **rate_deviances}

    with np.errstate(over="ignore", invalid="ignore"):
        loss_by_shift = np.array([combine(deviances_at(position), observation_counts, shares)
                                  for position in range(len(shifts))])
    if not np.all(np.isfinite(loss_by_shift)):
        raise OutputError(f"loss is not finite at some shifts (rate deviances {rate_deviances})")
    chosen, at_edge = choose_shift(shifts, loss_by_shift)
    terms = {
        "day0_shift": int(shifts[chosen]),
        "sources": source_terms(deviances_at(chosen), observation_counts, shares),
    }
    diagnostics = {
        "run_start_date": run.start_date.isoformat(),
        "data_cut_off": settings.data_cut_off.isoformat(),
        "scoring_window_days": window_days,
        "shifts": [int(shifts[0]), int(shifts[-1])],
        "excluded_counties": sorted(excluded_counties),
        "loss_by_shift": loss_by_shift,
        "day0_shift_at_range_edge": at_edge,
        "population": run.population,
        "simulated_deaths": run.deaths,
        "ever_infected": run.ever_infected,
        "simulated_mortality_rate": mortality,
        "simulated_morbidity_rate": morbidity,
        "priest_deaths_scored": len(priest_deaths),
        "priest_deaths_before_run_start": priests_before_start,
        "priest_deaths_after_data_cut_off": priests_after_cut_off,
        "priest_death_regions": int(np.unique(priest_deaths.regions).size),
        "priest_death_regions_without_deaths": priest_scores.regions_without_deaths,
        "priest_deaths_at_floor": int(priest_scores.at_floor_by_shift[chosen]),
        "court_rolls_scored": len(court_rolls),
        "court_rolls_before_run_start": courts_before_start,
        "court_rolls_after_data_cut_off": courts_after_cut_off,
        "court_rolls_in_excluded_counties": courts_in_excluded_counties,
        "court_roll_recorded_deaths": int(court_rolls.recorded_deaths.sum()),
        "court_roll_implied_deaths": float(court_scores.implied_deaths_by_shift[chosen]),
    }
    return float(loss_by_shift[chosen]), terms, diagnostics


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
    courts.add_argument("--tenant-fraction", type=float, default=1 / 13,
                        help="roll-recorded deaths / all deaths; 1/13: each Court-roll death stands for 13 deaths")
    courts.add_argument("--expected-count-floor", type=float, default=0.01, help="μ floor")
    courts.add_argument("--taper-midpoint", type=float, default=21.0, help="Lost-court taper m, days")
    courts.add_argument("--taper-width", type=float, default=5.0, help="Lost-court taper s, days")

    counties = parser.add_argument_group("Excluded counties (E 21b)")
    counties.add_argument(
        "--excluded-counties", type=lambda text: [name for name in text.split(",") if name], default=[],
        help="comma-separated counties, spelled as the world names them (e.g. KENT,DURHAM), whose Court rolls "
             "are not scored (their Priest deaths still are)",
    )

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
    settings = parser.parse_args(argv)
    if settings.shift_min > settings.shift_max:
        parser.error(f"--shift-min {settings.shift_min} is above --shift-max {settings.shift_max}")
    return settings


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
