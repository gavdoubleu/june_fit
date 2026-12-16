"""Build the COVID Regional death Targets from my_june's observed daily deaths.

Source: my_june (branch covid-2020-policy-timeline) data/infection_seeds_evidence/deaths_by_xlgu.csv,
rows with source_id = ukhsa_archive_nso_daily only: ONS/NRS certificate deaths involving COVID-19, by
date of occurrence and usual residence, daily, for the 11 Regions (UKHSA archive
newDailyNsoDeathsByDeathDate; see that folder's README.md and sources.csv). #77 chose this series.

Keeps the Scoring window (2020-03-01 → 2020-06-30, #78) only. Within it each Region's rows must run
without gaps from its first row to the window end; the leading days before a Region's first row (its
first death) are written as 0, so every Region has every day. Stops on any other gap, a duplicate
Region-day, a period that is not one day, or a Region set other than the 11.

Usage:
    python build_targets.py MY_JUNE_DIR
Writes regional-death-targets.csv (date, region, deaths) and regional-death-targets-provenance.json
(my_june commit, the source file's sha256, the filter and the window) beside this script.
"""
import argparse
import csv
import datetime
import hashlib
import json
import subprocess
import sys
from pathlib import Path

DATA_DIRECTORY = Path(__file__).resolve().parent
SOURCE_PATH = Path("data") / "infection_seeds_evidence" / "deaths_by_xlgu.csv"
SOURCE_ID = "ukhsa_archive_nso_daily"
WINDOW_START = datetime.date(2020, 3, 1)
WINDOW_END = datetime.date(2020, 6, 30)
TARGETS_FILE = "regional-death-targets.csv"
PROVENANCE_FILE = "regional-death-targets-provenance.json"
REGIONS = ("London", "North West", "Yorkshire and The Humber", "North East", "West Midlands", "East Midlands",
           "South West", "East of England", "South East", "Wales", "Scotland")


def daily_deaths(rows, window_start=WINDOW_START, window_end=WINDOW_END):
    """{Region: [deaths on each day of the window]} from the source rows, zero-filled before each Region's
    first row; ValueError on anything else missing or inconsistent."""
    days = (window_end - window_start).days + 1
    by_region = {}
    for row in rows:
        if row["source_id"] != SOURCE_ID:
            continue
        start = datetime.date.fromisoformat(row["period_start"])
        if row["period_end"] != row["period_start"]:
            raise ValueError(f"{row['xlgu']} {start}: period is not one day ({row['period_end']})")
        if not window_start <= start <= window_end:
            continue
        series = by_region.setdefault(row["xlgu"], {})
        if start in series:
            raise ValueError(f"{row['xlgu']} {start}: two rows")
        series[start] = int(row["deaths"])
    if set(by_region) != set(REGIONS):
        raise ValueError(f"Regions in the window are {sorted(by_region)}, not the 11 {sorted(REGIONS)}")
    targets = {}
    for region in REGIONS:
        series = by_region[region]
        first = min(series)
        expected = {first + datetime.timedelta(days=day) for day in range((window_end - first).days + 1)}
        if set(series) != expected:
            missing = sorted(expected - set(series))
            raise ValueError(f"{region}: {len(missing)} days missing after its first row {first}, e.g. {missing[0]}")
        targets[region] = [series.get(window_start + datetime.timedelta(days=day), 0) for day in range(days)]
    return targets


def git_output(repository, *arguments):
    return subprocess.run(["git", "-C", str(repository), *arguments], check=True, capture_output=True,
                          text=True).stdout.strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("my_june", type=Path, help="my_june clone, on branch covid-2020-policy-timeline")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIRECTORY, help="where to write the Targets")
    arguments = parser.parse_args(argv)
    source = arguments.my_june / SOURCE_PATH
    with open(source, newline="") as source_file:
        targets = daily_deaths(csv.DictReader(source_file))

    with open(arguments.data_dir / TARGETS_FILE, "w", newline="") as targets_file:
        writer = csv.writer(targets_file, lineterminator="\n")
        writer.writerow(["date", "region", "deaths"])
        for region in REGIONS:
            for day, deaths in enumerate(targets[region]):
                writer.writerow([(WINDOW_START + datetime.timedelta(days=day)).isoformat(), region, deaths])
    source_dirty = bool(git_output(arguments.my_june, "status", "--porcelain", "--", str(SOURCE_PATH)))
    provenance = {
        "source_repository": "gavdoubleu/my_june",
        "source_branch": git_output(arguments.my_june, "rev-parse", "--abbrev-ref", "HEAD"),
        "source_commit": git_output(arguments.my_june, "rev-parse", "HEAD"),
        "source_file": SOURCE_PATH.as_posix(),
        "source_file_modified": source_dirty,
        "source_file_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "source_id": SOURCE_ID,
        "window": [WINDOW_START.isoformat(), WINDOW_END.isoformat()],
        "zero_filled": "days before each Region's first row in the window",
        "built_by": "projects/covid/data/build_targets.py",
    }
    (arguments.data_dir / PROVENANCE_FILE).write_text(json.dumps(provenance, indent=2) + "\n")
    for region in REGIONS:
        print(f"{region:26s} {sum(targets[region]):6d} deaths")
    print(f"total {sum(map(sum, targets.values()))}; wrote {arguments.data_dir / TARGETS_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
