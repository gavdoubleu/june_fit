"""Fake SEIR backend: chain-binomial SEIR-H-D model over weakly coupled Regions.

Run as:
    python model.py --config seir.yaml --out OUTPUT_DIR --seed SEED

Writes OUTPUT_DIR/daily.csv with columns date, region, nation, deaths, admissions.
Depends only on numpy and PyYAML; never imports june_fit.
"""

import argparse
import csv
import datetime
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import yaml

TOP_LEVEL_KEYS = {
    "start_date",
    "end_date",
    "dt",
    "coupling",
    "rates",
    "probabilities",
    "nations",
    "regions",
}
RATE_KEYS = {"latent", "infectious", "hospital"}
PROBABILITY_KEYS = {"hospitalisation", "death_in_hospital"}
REGION_KEYS = {"name", "nation", "population", "seed_date", "seed_count"}


class ConfigError(ValueError):
    """Raised when the model config is invalid."""


@dataclass(frozen=True)
class Region:
    name: str
    nation: str
    population: int
    seed_date: datetime.date
    seed_count: int


@dataclass(frozen=True)
class ModelConfig:
    start_date: datetime.date
    end_date: datetime.date
    dt: float
    coupling: float
    latent_rate: float
    infectious_rate: float
    hospital_rate: float
    hospitalisation_probability: float
    death_in_hospital_probability: float
    nation_transmission: dict
    regions: tuple


@dataclass(frozen=True)
class DailyCounts:
    dates: list
    regions: tuple
    admissions: np.ndarray  # shape (days, regions)
    deaths: np.ndarray  # shape (days, regions)


def _check_keys(section_name, section, allowed_keys):
    if not isinstance(section, dict):
        raise ConfigError(f"{section_name}: expected a mapping, got {type(section).__name__}")
    unknown_keys = set(section) - allowed_keys
    missing_keys = allowed_keys - set(section)
    if unknown_keys:
        raise ConfigError(f"{section_name}: unknown keys {sorted(unknown_keys)}")
    if missing_keys:
        raise ConfigError(f"{section_name}: missing keys {sorted(missing_keys)}")


def _parse_date(field_name, value):
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value))
    except ValueError:
        raise ConfigError(f"{field_name}: not an ISO date: {value!r}") from None


def _parse_number(field_name, value, lower, upper, lower_inclusive=True, upper_inclusive=True):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{field_name}: expected a number, got {value!r}")
    number = float(value)
    too_low = number < lower if lower_inclusive else number <= lower
    too_high = number > upper if upper_inclusive else number >= upper
    if not math.isfinite(number) or too_low or too_high:
        lower_bracket = "[" if lower_inclusive else "("
        upper_bracket = "]" if upper_inclusive else ")"
        raise ConfigError(
            f"{field_name}: {value!r} outside {lower_bracket}{lower}, {upper}{upper_bracket}"
        )
    return number


def _parse_positive_int(field_name, value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{field_name}: expected a positive integer, got {value!r}")
    return value


def parse_config(raw_config):
    """Check a loaded YAML config and turn it into a ModelConfig."""
    _check_keys("config", raw_config, TOP_LEVEL_KEYS)
    _check_keys("rates", raw_config["rates"], RATE_KEYS)
    _check_keys("probabilities", raw_config["probabilities"], PROBABILITY_KEYS)

    start_date = _parse_date("start_date", raw_config["start_date"])
    end_date = _parse_date("end_date", raw_config["end_date"])
    if end_date < start_date:
        raise ConfigError(f"end_date {end_date} is before start_date {start_date}")

    dt = _parse_number("dt", raw_config["dt"], 0, math.inf, lower_inclusive=False)
    if dt != 1:
        raise ConfigError(f"dt: only a daily step (1) is supported, got {dt}")
    coupling = _parse_number("coupling", raw_config["coupling"], 0, 1)

    rates = raw_config["rates"]
    probabilities = raw_config["probabilities"]

    nations = raw_config["nations"]
    if not isinstance(nations, dict) or not nations:
        raise ConfigError("nations: expected a non-empty mapping of name to transmission")
    nation_transmission = {
        str(nation_name): _parse_number(
            f"nations.{nation_name}", transmission, 0, math.inf
        )
        for nation_name, transmission in nations.items()
    }

    raw_regions = raw_config["regions"]
    if not isinstance(raw_regions, list) or not raw_regions:
        raise ConfigError("regions: expected a non-empty list")
    regions = []
    seen_region_names = set()
    for region_index, raw_region in enumerate(raw_regions):
        label = f"regions[{region_index}]"
        _check_keys(label, raw_region, REGION_KEYS)
        name = str(raw_region["name"])
        if name in seen_region_names:
            raise ConfigError(f"{label}: duplicate region name {name!r}")
        seen_region_names.add(name)
        nation = str(raw_region["nation"])
        if nation not in nation_transmission:
            raise ConfigError(f"{label}: nation {nation!r} not in nations")
        population = _parse_positive_int(f"{label}.population", raw_region["population"])
        seed_count = _parse_positive_int(f"{label}.seed_count", raw_region["seed_count"])
        if seed_count > population:
            raise ConfigError(f"{label}: seed_count {seed_count} exceeds population {population}")
        seed_date = _parse_date(f"{label}.seed_date", raw_region["seed_date"])
        if not start_date <= seed_date <= end_date:
            raise ConfigError(
                f"{label}: seed_date {seed_date} outside run {start_date} to {end_date}"
            )
        regions.append(Region(name, nation, population, seed_date, seed_count))

    return ModelConfig(
        start_date=start_date,
        end_date=end_date,
        dt=dt,
        coupling=coupling,
        latent_rate=_parse_number("rates.latent", rates["latent"], 0, math.inf, lower_inclusive=False),
        infectious_rate=_parse_number(
            "rates.infectious", rates["infectious"], 0, math.inf, lower_inclusive=False
        ),
        hospital_rate=_parse_number(
            "rates.hospital", rates["hospital"], 0, math.inf, lower_inclusive=False
        ),
        hospitalisation_probability=_parse_number(
            "probabilities.hospitalisation", probabilities["hospitalisation"], 0, 1
        ),
        death_in_hospital_probability=_parse_number(
            "probabilities.death_in_hospital", probabilities["death_in_hospital"], 0, 1
        ),
        nation_transmission=nation_transmission,
        regions=tuple(regions),
    )


def load_config(config_path):
    with open(config_path) as config_file:
        try:
            raw_config = yaml.safe_load(config_file)
        except yaml.YAMLError as error:
            raise ConfigError(f"{config_path}: invalid YAML: {error}") from None
    return parse_config(raw_config)


def simulate(config, seed):
    """Run the model; return daily admissions and deaths per Region."""
    if seed == 0:
        raise ValueError("seed 0 is not allowed")
    rng = np.random.default_rng(seed)

    region_count = len(config.regions)
    day_count = (config.end_date - config.start_date).days + 1
    dates = [config.start_date + datetime.timedelta(days=day) for day in range(day_count)]

    population = np.array([region.population for region in config.regions], dtype=np.int64)
    transmission = np.array(
        [config.nation_transmission[region.nation] for region in config.regions]
    )
    seed_day = np.array(
        [(region.seed_date - config.start_date).days for region in config.regions]
    )
    seed_count = np.array([region.seed_count for region in config.regions], dtype=np.int64)
    total_population = population.sum()

    susceptible = population.copy()
    exposed = np.zeros(region_count, dtype=np.int64)
    infectious = np.zeros(region_count, dtype=np.int64)
    hospital = np.zeros(region_count, dtype=np.int64)

    latent_probability = 1 - math.exp(-config.latent_rate * config.dt)
    infectious_exit_probability = 1 - math.exp(-config.infectious_rate * config.dt)
    hospital_exit_probability = 1 - math.exp(-config.hospital_rate * config.dt)

    admissions = np.zeros((day_count, region_count), dtype=np.int64)
    deaths = np.zeros((day_count, region_count), dtype=np.int64)

    for day in range(day_count):
        # Ignitions: seeds move S -> I on the seeding date.
        seeding_today = seed_day == day
        susceptible[seeding_today] -= seed_count[seeding_today]
        infectious[seeding_today] += seed_count[seeding_today]

        local_prevalence = infectious / population
        global_prevalence = infectious.sum() / total_population
        force_of_infection = transmission * (
            (1 - config.coupling) * local_prevalence + config.coupling * global_prevalence
        )
        # No infections in a Region before its Ignition, even via coupling.
        force_of_infection[seed_day > day] = 0.0
        infection_probability = 1 - np.exp(-force_of_infection * config.dt)

        new_exposed = rng.binomial(susceptible, infection_probability)
        new_infectious = rng.binomial(exposed, latent_probability)
        infectious_exits = rng.binomial(infectious, infectious_exit_probability)
        new_admissions = rng.binomial(infectious_exits, config.hospitalisation_probability)
        hospital_exits = rng.binomial(hospital, hospital_exit_probability)
        new_deaths = rng.binomial(hospital_exits, config.death_in_hospital_probability)

        susceptible -= new_exposed
        exposed += new_exposed - new_infectious
        infectious += new_infectious - infectious_exits
        hospital += new_admissions - hospital_exits

        admissions[day] = new_admissions
        deaths[day] = new_deaths

    return DailyCounts(dates, config.regions, admissions, deaths)


def write_daily_csv(daily_counts, output_path):
    with open(output_path, "w", newline="") as output_file:
        writer = csv.writer(output_file, lineterminator="\n")
        writer.writerow(["date", "region", "nation", "deaths", "admissions"])
        for day, date in enumerate(daily_counts.dates):
            for region_index, region in enumerate(daily_counts.regions):
                writer.writerow(
                    [
                        date.isoformat(),
                        region.name,
                        region.nation,
                        int(daily_counts.deaths[day, region_index]),
                        int(daily_counts.admissions[day, region_index]),
                    ]
                )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True, type=Path, help="seir.yaml config")
    parser.add_argument("--out", required=True, type=Path, help="output directory")
    parser.add_argument("--seed", required=True, type=int, help="non-zero RNG seed")
    arguments = parser.parse_args(argv)

    if arguments.seed == 0:
        parser.error("--seed must be non-zero")
    try:
        config = load_config(arguments.config)
    except (ConfigError, OSError) as error:
        print(f"model.py: config error: {error}", file=sys.stderr)
        return 2

    daily_counts = simulate(config, arguments.seed)
    arguments.out.mkdir(parents=True, exist_ok=True)
    write_daily_csv(daily_counts, arguments.out / "daily.csv")
    return 0


if __name__ == "__main__":
    sys.exit(main())
