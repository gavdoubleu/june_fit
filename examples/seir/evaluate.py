"""Evaluator for the Fake SEIR backend: score a Trial's daily.csv against the synthetic Targets.

Run as:
    python evaluate.py --trial-dir TRIAL_DIR --data DATA_DIR --out RESULT_PATH

Deaths are scored per Region and admissions per Nation (summed over Regions), over the
data's dates; days the model did not cover count as zero. The loss is core Poisson deviance
(μ floored at 1), normalised per Data source and combined with Shares deaths 0.7, admissions 0.3.
Writes RESULT_PATH; on bad or missing output writes a failed result and exits 1.
"""

import argparse
import csv
import datetime
import sys
from pathlib import Path

import numpy as np

from june_fit.loss import combine, poisson_deviance, write_failure, write_result

SHARES = {"deaths": 0.7, "admissions": 0.3}
OUTPUT_COLUMNS = ["date", "region", "nation", "deaths", "admissions"]


class OutputError(ValueError):
    """The model output is missing or malformed."""


def read_targets(path, key_column, count_column):
    """Data file as {(date, key): count}."""
    with open(path, newline="") as data_file:
        return {
            (row["date"], row[key_column]): int(row[count_column])
            for row in csv.DictReader(data_file)
        }


def parse_count(value, where):
    try:
        count = int(value)
    except ValueError:
        raise OutputError(f"{where}: count {value!r} is not an integer") from None
    if count < 0:
        raise OutputError(f"{where}: count {count} is negative")
    return count


def read_output(path, regions, nations):
    """Model daily.csv as ({(date, region): deaths}, {(date, nation): admissions})."""
    if not path.is_file():
        raise OutputError(f"model output not found: {path}")
    deaths, admissions = {}, {}
    with open(path, newline="") as output_file:
        reader = csv.DictReader(output_file)
        if reader.fieldnames != OUTPUT_COLUMNS:
            raise OutputError(f"{path.name}: columns {reader.fieldnames}, expected {OUTPUT_COLUMNS}")
        for line_number, row in enumerate(reader, start=2):
            where = f"{path.name} line {line_number}"
            try:
                datetime.date.fromisoformat(row["date"])
            except (TypeError, ValueError):
                raise OutputError(f"{where}: bad date {row['date']!r}") from None
            if row["region"] not in regions:
                raise OutputError(f"{where}: unknown region {row['region']!r}")
            if row["nation"] not in nations:
                raise OutputError(f"{where}: unknown nation {row['nation']!r}")
            region_key, nation_key = (row["date"], row["region"]), (row["date"], row["nation"])
            if region_key in deaths:
                raise OutputError(f"{where}: duplicate row for {row['region']} on {row['date']}")
            deaths[region_key] = parse_count(row["deaths"], where)
            admissions[nation_key] = admissions.get(nation_key, 0) + parse_count(row["admissions"], where)
    return deaths, admissions


def aligned(targets, model_counts):
    """Observed and expected arrays over the Targets' keys; keys the model lacks count as zero."""
    keys = sorted(targets)
    observed = np.array([targets[key] for key in keys], dtype=float)
    expected = np.array([model_counts.get(key, 0) for key in keys], dtype=float)
    return observed, expected


def evaluate(trial_dir, data_dir, result_path):
    death_targets = read_targets(data_dir / "deaths.csv", "region", "deaths")
    admission_targets = read_targets(data_dir / "admissions.csv", "nation", "admissions")
    regions = {region for _, region in death_targets}
    nations = {nation for _, nation in admission_targets}
    model_deaths, model_admissions = read_output(trial_dir / "output" / "daily.csv", regions, nations)

    deviances, observed_counts = {}, {}
    for source, targets, model_counts in (
        ("deaths", death_targets, model_deaths),
        ("admissions", admission_targets, model_admissions),
    ):
        observed, expected = aligned(targets, model_counts)
        deviances[source] = poisson_deviance(observed, expected)
        observed_counts[source] = observed.sum()
    loss = combine(deviances, observed_counts, SHARES)
    write_result(result_path, loss, terms=deviances)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--trial-dir", required=True, type=Path, help="Trial dir holding output/daily.csv")
    parser.add_argument("--data", required=True, type=Path, help="dir holding deaths.csv and admissions.csv")
    parser.add_argument("--out", required=True, type=Path, help="where to write the result (fit.yaml's {result_path})")
    arguments = parser.parse_args(argv)
    try:
        evaluate(arguments.trial_dir, arguments.data, arguments.out)
    except OutputError as error:
        write_failure(arguments.out, str(error))
        print(f"evaluate.py: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
