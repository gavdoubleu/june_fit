"""Cut the Evaluator's end-to-end fixture from a full-window plague smoke run.

Keeps the people whose home Region is a Court-roll Region or one of the
Priest-death Regions with the most Priest deaths, and of the events file only
the datasets and fields the Evaluator's output reader uses. Writes
trial/run/simulation_events.h5 and trial/run/configs/simulation.yaml (the run
config's `time` block only) beside this file, as a Trial dir laid out the way
the fit's run command leaves it (run id `run`).

Usage (needs h5py, numpy, pandas, pyyaml):
    python make_fixture.py RUN_DIR [--priest-regions 300]
"""
import argparse
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
import yaml

FIXTURE_DIRECTORY = Path(__file__).parent
DATA_DIRECTORY = FIXTURE_DIRECTORY.parents[1] / "data"
OUTPUT_DIRECTORY = FIXTURE_DIRECTORY / "trial" / "run"
KEPT_FIELDS = {
    "events/deaths": ["person_id", "time"],
    "events/infections": ["person_id", "time"],
    "lookups/people": ["person_id", "geo_unit_id"],
    "lookups/population_summary": ["person_id", "geo_unit_id"],
}


def fixture_geo_unit_ids(priest_region_count):
    """Geo unit ids of every Court-roll Region and the Priest-death Regions with the most Priest deaths."""
    regions = pd.read_csv(DATA_DIRECTORY / "target-regions.csv")
    courts = pd.read_csv(DATA_DIRECTORY / "court-roll-targets.csv")
    priests = pd.read_csv(DATA_DIRECTORY / "priest-death-targets.csv")
    court_names = {name for joined in courts.region_names for name in joined.split(";")}
    busiest_priest_names = set(priests.region_name.value_counts(sort=True).index[:priest_region_count])
    kept = regions[regions.region_name.isin(court_names | busiest_priest_names)]
    return kept.geo_unit_id.to_numpy()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--priest-regions", type=int, default=300)
    arguments = parser.parse_args()
    geo_unit_ids = fixture_geo_unit_ids(arguments.priest_regions)

    OUTPUT_DIRECTORY.joinpath("configs").mkdir(parents=True, exist_ok=True)
    with open(arguments.run_dir / "configs" / "simulation.yaml") as config_file:
        time_block = {"time": yaml.safe_load(config_file)["time"]}
    with open(OUTPUT_DIRECTORY / "configs" / "simulation.yaml", "w") as config_file:
        yaml.safe_dump(time_block, config_file)

    with h5py.File(arguments.run_dir / "simulation_events.h5", "r") as source:
        people = source["lookups/people"].fields(KEPT_FIELDS["lookups/people"])[:]
        kept_person_ids = people["person_id"][np.isin(people["geo_unit_id"], geo_unit_ids)]
        with h5py.File(OUTPUT_DIRECTORY / "simulation_events.h5", "w") as fixture:
            for path, fields in KEPT_FIELDS.items():
                rows = source[path].fields(fields)[:]
                if path == "lookups/population_summary":
                    rows = rows[np.isin(rows["geo_unit_id"], geo_unit_ids)]
                else:
                    rows = rows[np.isin(rows["person_id"], kept_person_ids)]
                fixture.create_dataset(path, data=rows, compression="gzip", compression_opts=9, shuffle=True)
                print(f"{path}: {len(rows):,} rows")


if __name__ == "__main__":
    main()
