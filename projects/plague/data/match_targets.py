"""Match the plague Targets to the Regions of a Medieval world.

Court roll windows and kinds (`court-roll-windows.csv`, from
build_court_roll_windows.py) do not depend on the world; only each manor's
Region (nearest within 3 km, by latitude and longitude) and its Manor base do.
The base is the matched Region, grown to the nearest Regions until its
population is at least the manor's recorded deaths (summed over its Targets). Priest deaths are rebuilt from the cleaned
priest file: "collated by lapse" records (marked only in the raw file),
institution before presentation, and records with no presentation, institution
or death date (no reference date) are dropped; each is matched to its nearest
Region. Lapse records are found by (name, presentation date, institution date),
with raw dates parsed as dd/mm/yy (13yy), dd/mm/yyyy or ISO; the script stops if
a lapse record is not in the cleaned file or shares its key with a non-lapse one.
Targets dated outside [run start, Data cut-off] are kept: the Evaluator leaves them out at scoring, from the run config (cost method requirement 21).
Regions are never matched by name or geo unit id: both change between worlds.

Reads only the world file and the in-project copies in raw/ (provenance:
raw/README.md). Stops if the court rolls, the Court roll windows or the priest
records, or the Targets matched from them, are empty.

Usage (needs h5py, pandas, scipy):
    python match_targets.py WORLD_H5
Writes court-roll-targets.csv, priest-death-targets.csv and target-regions.csv
(each Target Region's name and geo unit id, which the Evaluator needs to place
simulated deaths, whose output gives only the geo unit id, and its county, which
--excluded-counties goes by) beside this file.
"""
import re
import sys
from datetime import date
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

EARTH_RADIUS_KM = 6371.0
MANOR_MATCH_RADIUS_KM = 3.0
DATA_DIRECTORY = Path(__file__).parent
RAW_DIRECTORY = DATA_DIRECTORY / "raw"
COURT_ROLL_PATH = RAW_DIRECTORY / "df_total_clean.csv"
CLEANED_PRIEST_PATH = RAW_DIRECTORY / "Deaths_cleaned_with_nearest_manor_and_distance.csv"
RAW_PRIEST_PATH = RAW_DIRECTORY / "Black Death Predicted Death Dates 1st Pass 25 Feb 2026.csv"
WINDOWS_PATH = DATA_DIRECTORY / "court-roll-windows.csv"


def require_rows(frame, description):
    """Stop preparation if a source, or what is built from it, is empty."""
    if frame.empty:
        raise ValueError(f"No {description}: preparation would write empty Targets")
    return frame


def read_regions(world_path):
    """Return one row per Region: name, latitude, longitude, population, priests, county (its parent unit's name)."""
    with h5py.File(world_path, "r") as world:
        geography = pd.DataFrame({
            "geo_id": world["/geography/ids"][:],
            "latitude": world["/geography/latitudes"][:],
            "longitude": world["/geography/longitudes"][:],
            "name": [name.decode() for name in world["/metadata/names/geography"][:]],
            "parent_id": world["/geography/parent_ids"][:],
        })
        person_geo_ids = world["/population/geo_unit_ids"][:]
        is_priest = world["/population/properties/priest"][:].astype(bool)
    population = pd.Series(person_geo_ids).value_counts()
    priests = pd.Series(person_geo_ids[is_priest]).value_counts()
    regions = geography[geography.geo_id.isin(population.index)].reset_index(drop=True)
    regions["county"] = regions.parent_id.map(geography.set_index("geo_id").name)
    if regions.county.isna().any():
        raise ValueError(f"{world_path}: Regions with no county: {list(regions.name[regions.county.isna()])[:5]}")
    regions["population"] = regions.geo_id.map(population).astype(int)
    regions["priests"] = regions.geo_id.map(priests).fillna(0).astype(int)
    return regions


def unit_vectors(latitudes, longitudes):
    latitude_radians, longitude_radians = np.radians(latitudes), np.radians(longitudes)
    return np.column_stack([np.cos(latitude_radians) * np.cos(longitude_radians),
                            np.cos(latitude_radians) * np.sin(longitude_radians),
                            np.sin(latitude_radians)])


def match_nearest(regions, latitudes, longitudes):
    """Return the nearest Region's row for each point, with distance_km."""
    tree = cKDTree(unit_vectors(regions.latitude.values, regions.longitude.values))
    chord, index = tree.query(unit_vectors(np.asarray(latitudes, float), np.asarray(longitudes, float)))
    matched = regions.iloc[index].reset_index(drop=True)
    matched["distance_km"] = 2 * EARTH_RADIUS_KM * np.arcsin(np.clip(chord / 2, 0, 1))
    return matched


def manor_bases(regions, matched_regions, recorded_deaths):
    """Grow each manor's base from its matched Region to the nearest Regions, in
    order of distance from the matched Region, until its population is at least
    the manor's recorded deaths. Return region_names (";"-joined, matched Region
    first), base_population and base_radius_km per manor."""
    tree = cKDTree(unit_vectors(regions.latitude.values, regions.longitude.values))
    bases = {}
    for mdr_id, region in matched_regions.iterrows():
        names, population, radius_km = [region["name"]], region.population, 0.0
        neighbours = 1
        while population < recorded_deaths[mdr_id]:
            neighbours *= 2
            chord, index = tree.query(unit_vectors([region.latitude], [region.longitude]), k=neighbours + 1)
            names, population, radius_km = [region["name"]], region.population, 0.0
            for chord_length, row in zip(chord[0], index[0]):
                candidate = regions.iloc[row]
                if candidate["name"] == region["name"]:
                    continue
                if population >= recorded_deaths[mdr_id]:
                    break
                names.append(candidate["name"])
                population += candidate.population
                radius_km = 2 * EARTH_RADIUS_KM * np.arcsin(min(chord_length / 2, 1.0))
        bases[mdr_id] = (";".join(names), int(population), round(radius_km, 4))
    return pd.DataFrame.from_dict(bases, orient="index",
                                  columns=["region_names", "base_population", "base_radius_km"])


def court_roll_targets(regions, court_roll_path, windows_path):
    rolls = pd.read_csv(court_roll_path, index_col=0)
    manors = require_rows(rolls[rolls.MDR_ID != "X"].dropna(subset=["Latitude", "Longitude"])
                          .groupby("MDR_ID")[["Latitude", "Longitude"]].first(),
                          f"located manors in {court_roll_path}")
    matched = match_nearest(regions, manors.Latitude, manors.Longitude).set_index(manors.index)
    windows = require_rows(pd.read_csv(windows_path), f"Court roll windows in {windows_path}")
    windows = require_rows(windows[windows.mdr_id.map(matched.distance_km) <= MANOR_MATCH_RADIUS_KM].copy(),
                           "Court roll windows at manors matched to the world")
    recorded_deaths = windows.groupby("mdr_id").recorded_deaths.sum()
    bases = manor_bases(regions, matched.loc[recorded_deaths.index], recorded_deaths)
    windows.insert(2, "region_names", windows.mdr_id.map(bases.region_names))
    windows.insert(3, "base_population", windows.mdr_id.map(bases.base_population))
    windows.insert(4, "base_radius_km", windows.mdr_id.map(bases.base_radius_km))
    windows.insert(5, "match_distance_km", windows.mdr_id.map(matched.distance_km).round(4))
    return windows


RAW_DAY_MONTH_YEAR = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})")
RAW_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")


def parse_raw_date(text):
    """Return a raw priest-file date as YYYY-MM-DD, or None if blank.
    Accepts dd/mm/yy (year 13yy), dd/mm/yyyy and ISO (with any time part);
    anything else raises ValueError."""
    if pd.isna(text) or not str(text).strip():
        return None
    text = str(text).strip()
    if day_month_year := RAW_DAY_MONTH_YEAR.fullmatch(text):
        day, month, year = (int(part) for part in day_month_year.groups())
        year += 1300 if year < 100 else 0
    elif iso := RAW_ISO_DATE.match(text):
        year, month, day = (int(part) for part in iso.groups())
    else:
        raise ValueError(f"Unrecognised raw priest date: {text!r}")
    return date(year, month, day).isoformat()


def lapse_mask(priests, raw):
    """Return a boolean mask of the cleaned priest records that are "collated by
    lapse" in the raw file. Records are keyed by (name, presentation date,
    institution date). Raises if a raw lapse record has no cleaned match, or if
    its key is shared with a non-lapse raw record (dropping would be ambiguous)."""
    description = next(column for column in raw.columns if column.lower().startswith("description"))
    raw_is_lapse = raw[description].astype(str).str.contains("lapse", case=False)
    raw_keys = pd.Series([(name, parse_raw_date(presentation), parse_raw_date(institution))
                          for name, presentation, institution
                          in zip(raw.name, raw["Presentation date"], raw["Institution or Collation date"])],
                         index=raw.index)
    lapse_keys = set(raw_keys[raw_is_lapse])
    shared = lapse_keys & set(raw_keys[~raw_is_lapse])
    if shared:
        raise ValueError(f"Lapse keys shared with non-lapse raw records: {sorted(shared, key=str)}")
    cleaned_keys = [(name, None if pd.isna(presentation) else presentation,
                     None if pd.isna(institution) else institution)
                    for name, presentation, institution
                    in zip(priests.name, priests["Presentation datetime"], priests["Institution datetime"])]
    unmatched = lapse_keys - set(cleaned_keys)
    if unmatched:
        raise ValueError(f"Lapse records not found in the cleaned file: {sorted(unmatched, key=str)}")
    is_lapse = np.array([key in lapse_keys for key in cleaned_keys])
    if is_lapse.sum() != raw_is_lapse.sum():
        raise ValueError(f"{raw_is_lapse.sum()} raw lapse records but {is_lapse.sum()} cleaned matches")
    return is_lapse


def priest_death_targets(regions, cleaned_priest_path, raw_priest_path):
    priests = require_rows(pd.read_csv(cleaned_priest_path, index_col=0),
                           f"priest records in {cleaned_priest_path}")
    for column in ["Death datetime", "Presentation datetime", "Institution datetime"]:
        priests[column] = priests[column].where(priests[column].notna()).str[:10]
    is_lapse = lapse_mask(priests, require_rows(pd.read_csv(raw_priest_path), f"raw priest records in {raw_priest_path}"))
    presentation = priests["Presentation datetime"]
    institution = priests["Institution datetime"]
    institution_before_presentation = (presentation.notna() & institution.notna() & (institution < presentation)).values
    no_reference_date = (presentation.isna() & institution.isna() & priests["Death datetime"].isna()).values
    priests["reference_type"] = np.where(presentation.notna(), "presentation",
                                         np.where(institution.notna(), "institution", "death"))
    priests["reference_date"] = presentation.fillna(institution).fillna(priests["Death datetime"])
    dropped = is_lapse | institution_before_presentation | no_reference_date
    print(f"Priest deaths dropped: {dropped.sum()} of {len(priests)} (lapse {is_lapse.sum()}, "
          f"institution before presentation {institution_before_presentation.sum()}, "
          f"no reference date {no_reference_date.sum()}; a record may meet more than one)")
    kept = require_rows(priests[~dropped].reset_index(drop=True), "priest records left after the filters")
    assert kept.reference_date.notna().all()
    matched = match_nearest(regions, kept.latitude, kept.longitude)
    return pd.DataFrame({
        "name": kept.name, "latitude": kept.latitude, "longitude": kept.longitude,
        "reference_type": kept.reference_type, "reference_date": kept.reference_date,
        "region_name": matched.name, "region_population": matched.population,
        "region_priests": matched.priests, "match_distance_km": matched.distance_km.round(4),
    })


def target_regions(regions, courts, priests):
    """Name, geo unit id and county of every Region either Target file names, sorted by name."""
    names = set(priests.region_name) | {name for joined in courts.region_names for name in joined.split(";")}
    named = regions[regions.name.isin(names)]
    assert len(named) == len(names)
    return (named.rename(columns={"name": "region_name", "geo_id": "geo_unit_id"})
            [["region_name", "geo_unit_id", "county"]].sort_values("region_name").reset_index(drop=True))


def main():
    world_path = sys.argv[1]
    regions = read_regions(world_path)
    courts = court_roll_targets(regions, COURT_ROLL_PATH, WINDOWS_PATH)
    courts.to_csv(DATA_DIRECTORY / "court-roll-targets.csv", index=False)
    grown = courts[courts.base_radius_km > 0].drop_duplicates("mdr_id")
    print(f"Court roll Targets: {len(courts)} at {courts.mdr_id.nunique()} manors, "
          f"{courts.kind.value_counts().to_dict()}; bases grown: "
          f"{grown[['manor', 'region_names', 'base_population', 'base_radius_km']].to_dict('records')}")
    priests = priest_death_targets(regions, CLEANED_PRIEST_PATH, RAW_PRIEST_PATH)
    priests.to_csv(DATA_DIRECTORY / "priest-death-targets.csv", index=False)
    print(f"Priest deaths: {len(priests)} at {priests.region_name.nunique()} Regions, "
          f"{priests.reference_type.value_counts().to_dict()}")
    target_regions(regions, courts, priests).to_csv(DATA_DIRECTORY / "target-regions.csv", index=False)


if __name__ == "__main__":
    main()
