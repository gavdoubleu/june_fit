"""Generate the synthetic Targets for the Fake SEIR backend.

Runs the model on the hand-written truth config with the truth seed and writes,
deterministically, into data/:
    deaths.csv      date, region, deaths      (per Region)
    admissions.csv  date, nation, admissions  (per Nation)
    truth.json      Truth parameters, truth seed, truth config name

Run as:
    python make_data.py
"""

import csv
import json
import sys
from pathlib import Path

import numpy as np

from model import load_config, simulate

EXAMPLE_DIR = Path(__file__).resolve().parent
DATA_DIR = EXAMPLE_DIR / "data"
TRUTH_CONFIG_NAME = "truth_seir.yaml"
TRUTH_SEED = 20200101
TRUTH_PARAMETERS = {"beta": 0.5, "ignition_offset": 0}


def _write_csv(path, header, rows):
    with open(path, "w", newline="") as output_file:
        writer = csv.writer(output_file, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(sorted(rows))


def main():
    config = load_config(DATA_DIR / TRUTH_CONFIG_NAME)
    daily_counts = simulate(config, TRUTH_SEED)

    deaths_rows = [
        (date.isoformat(), region.name, int(daily_counts.deaths[day, region_index]))
        for day, date in enumerate(daily_counts.dates)
        for region_index, region in enumerate(daily_counts.regions)
    ]

    nation_names = sorted({region.nation for region in daily_counts.regions})
    admissions_rows = []
    for nation_name in nation_names:
        nation_mask = np.array(
            [region.nation == nation_name for region in daily_counts.regions]
        )
        nation_admissions = daily_counts.admissions[:, nation_mask].sum(axis=1)
        admissions_rows.extend(
            (date.isoformat(), nation_name, int(nation_admissions[day]))
            for day, date in enumerate(daily_counts.dates)
        )

    _write_csv(DATA_DIR / "deaths.csv", ["date", "region", "deaths"], deaths_rows)
    _write_csv(
        DATA_DIR / "admissions.csv", ["date", "nation", "admissions"], admissions_rows
    )

    truth = {
        "parameters": TRUTH_PARAMETERS,
        "seed": TRUTH_SEED,
        "config": TRUTH_CONFIG_NAME,
    }
    with open(DATA_DIR / "truth.json", "w") as truth_file:
        json.dump(truth, truth_file, indent=2, sort_keys=True)
        truth_file.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
