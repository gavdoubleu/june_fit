"""COVID Evaluator: score one Trial's JUNE2 run of the gb_2020 world against the Regional death Targets.

Run as:
    python evaluate.py --trial-dir TRIAL_DIR --data DATA_DIR --out RESULT_PATH [scoring settings]

The decided evaluate command (every scoring setting at its decided value), ready for fit.yaml:

    {evaluator_python} evaluate.py --trial-dir {trial_dir} --data {data_dir} --out {result_path} --run-id run
      --window-start 2020-03-01 --window-end 2020-06-30
      --design-effect-rho 0.02 --cluster-population 180000 --expected-count-floor 1.0

Reads, from the run dir TRIAL_DIR/<run id> (JUNE2 `--runs-dir TRIAL_DIR --run-id <run id>`):
- manifest.yaml, for `lineage.world_path`: the world the run used;
- configs/simulation.yaml, the config snapshot, for `time.start_date` and `time.end_date` (any start moved
  by the Ignition offset is already in it; JUNE2's `--days` override is not honoured, the fitter never
  passes it);
- simulation_events.h5, for `/events/deaths` (`person_id`, `time`). No such dataset means no deaths.
A death at time t (days) falls on start_date + floor(t), in the Region of the person's home, from
DATA_DIR/region-lookup.npz (built by data/build_region_lookup.py from the world file).

The lookup records the world's fingerprint (root attributes creation_timestamp, num_people, num_geo_units,
MAY_version). The run's world is opened at `lineage.world_path` and only those attributes are read; a
missing manifest or world file, or a different fingerprint, is refused. The Evaluator id does not hash
data files, so this guard stands in for it (#88).

Scores each of the 11 Regions' daily deaths over the Scoring window with core `poisson_deviance` (one
Data source per Region, #77, #88), and combines them with core `combine` and design-effect Shares
computed here from REGION_POPULATIONS (#77). A Region with no model deaths is scored, not failed. Model
deaths outside the Scoring window are not scored. Days before the run start count as 0 model deaths; a
run ending before the window ends is a Model failure (its unrun days are unknown, not zero).

Missing or malformed output, a refused world, a missing or mismatched lookup, or a non-finite loss
writes a failed result and exits 1.

All of the Evaluator lives in this one file: the core's Evaluator id hashes the evaluate command and
this script's bytes only, so a change to scoring code, or to the Region populations, anywhere else
would not change the id.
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

from june_fit.loss import MU_FLOOR, combine, poisson_deviance, write_failure, write_result

# The 11 Regions by Region code (the order of the world's level-0 units), with their populations from
# my_june data/infection_fatality_by_xlgu.csv (branch covid-2020-policy-timeline, 1b2a72b). The Shares
# are computed from these, so they are part of this script's bytes and of the Evaluator id.
REGION_POPULATIONS = (
    ("London", 8_798_704),
    ("North West", 7_418_055),
    ("Yorkshire and The Humber", 5_480_506),
    ("North East", 2_647_360),
    ("West Midlands", 5_950_871),
    ("East Midlands", 4_880_458),
    ("South West", 5_700_685),
    ("East of England", 6_335_166),
    ("South East", 9_279_413),
    ("Wales", 3_107_336),
    ("Scotland", 5_439_762),
)
REGIONS = tuple(name for name, _ in REGION_POPULATIONS)

TARGETS_FILE = "regional-death-targets.csv"
REGION_CODES_FILE = "region-codes.csv"
REGION_LOOKUP_FILE = "region-lookup.npz"
REGION_LOOKUP_BUILDER = "projects/covid/data/build_region_lookup.py"
# World root attributes the lookup is fingerprinted by.
FINGERPRINT_ATTRIBUTES = ("creation_timestamp", "num_people", "num_geo_units", "MAY_version")

EVENTS_FILE = "simulation_events.h5"
MANIFEST_FILE = "manifest.yaml"
RUN_CONFIG_FILE = Path("configs") / "simulation.yaml"


class OutputError(ValueError):
    """The Trial can't be scored for a reason a Rescore could not fix by itself: missing or malformed
    run output, a refused world, or a missing or mismatched Region lookup. A Model failure."""


# Shares.


def design_effect_shares(populations, rho, cluster_population):
    """Share of each Region: n / (1 + (n − 1)ρ), n = population / cluster_population, normalised to 1 (#77)."""
    if not 0 <= rho <= 1:
        raise ValueError(f"design-effect rho must be in [0, 1], got {rho}")
    if not cluster_population > 0:
        raise ValueError(f"cluster population must be positive, got {cluster_population}")
    clusters = np.asarray(populations, dtype=float) / cluster_population
    information = clusters / (1 + (clusters - 1) * rho)
    return information / information.sum()


# Data dir: Targets, Region codes, Region lookup.


def window_dates(window_start, window_end):
    return [window_start + datetime.timedelta(days=day) for day in range((window_end - window_start).days + 1)]


def read_region_codes(data_dir):
    """Check the Data dir's Region codes name the Regions in this script's order."""
    path = data_dir / REGION_CODES_FILE
    with open(path, newline="") as codes_file:
        names = {int(row["code"]): row["region"] for row in csv.DictReader(codes_file)}
    expected = dict(enumerate(REGIONS))
    if names != expected:
        raise OutputError(f"{path}: Region codes {names} are not this Evaluator's {expected}")


def read_targets(data_dir, window_start, window_end):
    """Observed daily deaths in the Scoring window: array (Region code, day of window)."""
    path = data_dir / TARGETS_FILE
    dates = window_dates(window_start, window_end)
    day_of = {date: day for day, date in enumerate(dates)}
    region_of = {name: code for code, name in enumerate(REGIONS)}
    observed = np.full((len(REGIONS), len(dates)), -1, dtype=np.int64)
    with open(path, newline="") as targets_file:
        for row in csv.DictReader(targets_file):
            date = datetime.date.fromisoformat(row["date"])
            if date not in day_of:
                continue
            if row["region"] not in region_of:
                raise ValueError(f"{path}: unknown Region {row['region']!r}")
            code, day = region_of[row["region"]], day_of[date]
            if observed[code, day] != -1:
                raise ValueError(f"{path}: two rows for {row['region']} on {date}")
            observed[code, day] = int(row["deaths"])
    missing = np.argwhere(observed < 0)
    if missing.size:
        code, day = missing[0]
        raise ValueError(f"{path}: {len(missing)} Region-days of the Scoring window have no Target, "
                         f"e.g. {REGIONS[code]} on {dates[day]}")
    return observed


@dataclass(frozen=True)
class RegionLookup:
    """Region code of each person, indexed by person id, and the fingerprint of the world it came from."""

    region: np.ndarray
    world_path: str
    world_sha256: str
    fingerprint: dict


def read_region_lookup(data_dir):
    path = data_dir / REGION_LOOKUP_FILE
    if not path.is_file():
        raise OutputError(f"Region lookup not found: {path}; build it with {REGION_LOOKUP_BUILDER}")
    try:
        with np.load(path, allow_pickle=False) as lookup:
            return RegionLookup(
                region=lookup["region"],
                world_path=str(lookup["world_path"]),
                world_sha256=str(lookup["world_sha256"]),
                fingerprint={name: str(lookup[name]) for name in FINGERPRINT_ATTRIBUTES},
            )
    except (OSError, KeyError, ValueError) as error:
        raise OutputError(f"{path}: malformed Region lookup ({error}); rebuild it with {REGION_LOOKUP_BUILDER}") \
            from None


def world_fingerprint(world):
    """The fingerprint attributes of an open world file, as strings (as the lookup stores them)."""
    return {name: str(world.attrs[name].decode() if isinstance(world.attrs[name], bytes) else world.attrs[name])
            for name in FINGERPRINT_ATTRIBUTES}


# Run dir.


def read_world_path(run_dir):
    """The world the run used: `lineage.world_path` in the run's manifest.yaml."""
    path = run_dir / MANIFEST_FILE
    if not path.is_file():
        raise OutputError(f"run manifest not found: {path}; can't tell which world the run used")
    try:
        with open(path) as manifest_file:
            world_path = yaml.safe_load(manifest_file)["lineage"]["world_path"]
    except (yaml.YAMLError, KeyError, TypeError) as error:
        raise OutputError(f"{path}: no lineage.world_path ({error})") from None
    if not isinstance(world_path, str) or not world_path:
        raise OutputError(f"{path}: lineage.world_path is {world_path!r}")
    if not Path(world_path).is_absolute():
        raise OutputError(f"{path}: lineage.world_path {world_path!r} is relative; disease_sim must be given "
                          "an absolute --world")
    return Path(world_path)


def check_world(world_path, lookup):
    """Refuse a run whose world isn't the one the lookup was built from."""
    if not world_path.is_file():
        raise OutputError(f"the run's world {world_path} is missing; the Region lookup's world can't be checked")
    try:
        with h5py.File(world_path, "r") as world:
            fingerprint = world_fingerprint(world)
    except (OSError, KeyError) as error:
        raise OutputError(f"the run's world {world_path}: can't read its fingerprint ({error})") from None
    if fingerprint != lookup.fingerprint:
        raise OutputError(f"the run's world {world_path} (fingerprint {fingerprint}) is not the Region lookup's "
                          f"{lookup.world_path} (fingerprint {lookup.fingerprint})")


def read_run_dates(run_dir):
    """Run start and end dates from the run's config snapshot (`time.start_date`, `time.end_date`)."""
    path = run_dir / RUN_CONFIG_FILE
    if not path.is_file():
        raise OutputError(f"run config not found: {path}")
    try:
        with open(path) as config_file:
            time = yaml.safe_load(config_file)["time"]
        return (datetime.date.fromisoformat(str(time["start_date"])),
                datetime.date.fromisoformat(str(time["end_date"])))
    except (yaml.YAMLError, KeyError, TypeError, ValueError) as error:
        raise OutputError(f"{path}: no valid time.start_date and time.end_date ({error})") from None


def read_deaths(run_dir):
    """(person ids, times in days from the run start) of every death; none if /events/deaths is absent."""
    path = run_dir / EVENTS_FILE
    if not path.is_file():
        raise OutputError(f"run output not found: {path}")
    try:
        events = h5py.File(path, "r")
    except OSError as error:
        raise OutputError(f"{path}: not a readable HDF5 file ({error})") from None
    with events:
        if "events" not in events:
            raise OutputError(f"{EVENTS_FILE}: no /events group")
        if "deaths" not in events["events"]:
            return np.empty(0, dtype=np.int64), np.empty(0, dtype=float)
        try:
            deaths = events["events/deaths"].fields(["person_id", "time"])[:]
        except (KeyError, ValueError, TypeError) as error:
            raise OutputError(f"{EVENTS_FILE}: can't read person_id and time from /events/deaths ({error})") \
                from None
    person_ids, times = deaths["person_id"].astype(np.int64), deaths["time"].astype(float)
    if not np.all(np.isfinite(times)) or np.any(times < 0):
        raise OutputError(f"{EVENTS_FILE}: death times must be finite and not negative")
    if np.unique(person_ids).size != person_ids.size:
        raise OutputError(f"{EVENTS_FILE}: a person dies more than once")
    return person_ids, times


def death_regions(person_ids, lookup):
    """Region code of each dead person's home."""
    outside = (person_ids < 0) | (person_ids >= lookup.region.size)
    if np.any(outside):
        raise OutputError(f"{np.count_nonzero(outside)} dead person ids are outside the Region lookup "
                          f"(0…{lookup.region.size - 1}), e.g. {person_ids[outside][0]}")
    regions = lookup.region[person_ids].astype(np.int64)
    unassigned = (regions < 0) | (regions >= len(REGIONS))
    if np.any(unassigned):
        raise OutputError(f"{np.count_nonzero(unassigned)} dead people have no Region in the lookup, "
                          f"e.g. person {person_ids[unassigned][0]}")
    return regions


# Scoring.


def modelled_deaths(regions, times, start_date, window_start, window_days):
    """Model daily deaths in the Scoring window, array (Region code, day of window), and the counts of
    deaths before and after it."""
    days = (start_date - window_start).days + np.floor(times).astype(np.int64)
    before, after = days < 0, days >= window_days
    inside = ~(before | after)
    modelled = np.bincount(regions[inside] * window_days + days[inside],
                           minlength=len(REGIONS) * window_days).reshape(len(REGIONS), window_days)
    return modelled, int(np.count_nonzero(before)), int(np.count_nonzero(after))


def evaluate(trial_dir, data_dir, settings):
    """Score a Trial; return (loss, terms, diagnostics). Raises OutputError if it can't be scored."""
    run_dir = trial_dir / settings.run_id
    window_start, window_end = settings.window_start, settings.window_end
    window_days = (window_end - window_start).days + 1
    shares = design_effect_shares([population for _, population in REGION_POPULATIONS],
                                  settings.design_effect_rho, settings.cluster_population)
    read_region_codes(data_dir)
    observed = read_targets(data_dir, window_start, window_end)

    lookup = read_region_lookup(data_dir)
    world_path = read_world_path(run_dir)
    check_world(world_path, lookup)
    start_date, end_date = read_run_dates(run_dir)
    if end_date < window_end:
        raise OutputError(f"the run ends on {end_date}, before the Scoring window ends on {window_end}")
    person_ids, times = read_deaths(run_dir)
    regions = death_regions(person_ids, lookup)
    modelled, before_window, after_window = modelled_deaths(regions, times, start_date, window_start, window_days)

    deviances = {name: poisson_deviance(observed[code], modelled[code], floor=settings.expected_count_floor)
                 for code, name in enumerate(REGIONS)}
    observed_totals = {name: int(observed[code].sum()) for code, name in enumerate(REGIONS)}
    share_of = {name: float(shares[code]) for code, name in enumerate(REGIONS)}
    loss = combine(deviances, observed_totals, share_of)
    diagnostics = {
        "run_start_date": start_date.isoformat(),
        "run_end_date": end_date.isoformat(),
        "scoring_window": [window_start.isoformat(), window_end.isoformat()],
        "world_path": str(world_path),
        "model_deaths": int(person_ids.size),
        "model_deaths_before_window": before_window,
        "model_deaths_after_window": after_window,
        "regions": {name: {"observed": observed_totals[name], "modelled": int(modelled[code].sum()),
                           "share": share_of[name]}
                    for code, name in enumerate(REGIONS)},
    }
    return loss, deviances, diagnostics


# CLI entry.


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__.splitlines()[0], formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    paths = parser.add_argument_group("core interface")
    paths.add_argument("--trial-dir", required=True, type=Path, help="Trial dir holding the run dir")
    paths.add_argument("--data", required=True, type=Path,
                       help=f"dir holding {TARGETS_FILE}, {REGION_CODES_FILE} and {REGION_LOOKUP_FILE}")
    paths.add_argument("--out", required=True, type=Path, help="where to write the result (fit.yaml's {result_path})")
    paths.add_argument("--run-id", default="run", help="run dir inside the Trial dir (disease_sim --run-id)")

    window = parser.add_argument_group("Scoring window (#78), inclusive")
    window.add_argument("--window-start", type=datetime.date.fromisoformat, default=datetime.date(2020, 3, 1))
    window.add_argument("--window-end", type=datetime.date.fromisoformat, default=datetime.date(2020, 6, 30))

    shares = parser.add_argument_group("design-effect Shares (#77)")
    shares.add_argument("--design-effect-rho", type=float, default=0.02, help="ρ, within-Region correlation")
    shares.add_argument("--cluster-population", type=float, default=180_000,
                        help="people per independent cluster (about one LAD)")

    likelihood = parser.add_argument_group("Poisson deviance (#88)")
    likelihood.add_argument("--expected-count-floor", type=float, default=MU_FLOOR,
                            help="μ floor of each Region-day's model count")
    settings = parser.parse_args(argv)
    if settings.window_end < settings.window_start:
        parser.error(f"--window-end {settings.window_end} is before --window-start {settings.window_start}")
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
