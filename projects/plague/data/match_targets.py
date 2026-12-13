"""Match the plague Targets to the Regions of a Medieval world.

Court roll windows and kinds (`court-roll-windows.csv`) do not depend on the
world; only each manor's Region (nearest within 3 km, by latitude and
longitude) and its population do. Priest deaths are rebuilt from the cleaned
priest file: "collated by lapse" records (marked only in the raw file),
institution before presentation, and reference dates outside
[run start, Data cut-off] are dropped; each is matched to its nearest Region.
Regions are never matched by name or geo unit id: both change between worlds.

Usage (needs h5py, pandas, scipy):
    python match_targets.py WORLD_H5 ANALYSE_EVENTS_DATA_DIR RAW_PRIEST_CSV
Writes court-roll-targets.csv and priest-death-targets.csv beside this file.
"""
import sys
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

EARTH_RADIUS_KM = 6371.0
MANOR_MATCH_RADIUS_KM = 3.0
RUN_START = "1348-06-01"
DATA_CUT_OFF = "1350-01-30"
DATA_DIRECTORY = Path(__file__).parent


def read_regions(world_path):
    """Return one row per Region: name, latitude, longitude, population, priests."""
    with h5py.File(world_path, "r") as world:
        geography = pd.DataFrame({
            "geo_id": world["/geography/ids"][:],
            "latitude": world["/geography/latitudes"][:],
            "longitude": world["/geography/longitudes"][:],
            "name": [name.decode() for name in world["/metadata/names/geography"][:]],
        })
        person_geo_ids = world["/population/geo_unit_ids"][:]
        is_priest = world["/population/properties/priest"][:].astype(bool)
    population = pd.Series(person_geo_ids).value_counts()
    priests = pd.Series(person_geo_ids[is_priest]).value_counts()
    regions = geography[geography.geo_id.isin(population.index)].reset_index(drop=True)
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


def court_roll_targets(regions, analyse_data_directory):
    rolls = pd.read_csv(Path(analyse_data_directory) / "df_total_clean.csv", index_col=0)
    manors = (rolls[rolls.MDR_ID != "X"].dropna(subset=["Latitude", "Longitude"])
              .groupby("MDR_ID")[["Latitude", "Longitude"]].first())
    matched = match_nearest(regions, manors.Latitude, manors.Longitude).set_index(manors.index)
    windows = pd.read_csv(DATA_DIRECTORY / "court-roll-windows.csv")
    windows = windows[windows.mdr_id.map(matched.distance_km) <= MANOR_MATCH_RADIUS_KM].copy()
    windows.insert(2, "region_name", windows.mdr_id.map(matched.name))
    windows.insert(3, "region_population", windows.mdr_id.map(matched.population))
    windows.insert(4, "match_distance_km", windows.mdr_id.map(matched.distance_km).round(4))
    return windows


def priest_death_targets(regions, analyse_data_directory, raw_priest_path):
    priests = pd.read_csv(Path(analyse_data_directory) / "Deaths_cleaned_with_nearest_manor_and_distance.csv",
                          index_col=0)
    for column in ["Death datetime", "Presentation datetime", "Institution datetime"]:
        priests[column] = priests[column].where(priests[column].notna()).str[:10]
    raw = pd.read_csv(raw_priest_path)
    description = raw.columns[2]
    lapse = raw[raw[description].astype(str).str.contains("lapse", case=False)]
    lapse_keys = {(name, "13" + date[6:8] + "-" + date[3:5] + "-" + date[0:2])
                  for name, date in zip(lapse.name, lapse["Institution or Collation date"])}
    is_lapse = np.array([(name, date) in lapse_keys
                         for name, date in zip(priests.name, priests["Institution datetime"])])
    presentation = priests["Presentation datetime"]
    institution = priests["Institution datetime"]
    institution_before_presentation = (presentation.notna() & institution.notna() & (institution < presentation)).values
    priests["reference_type"] = np.where(presentation.notna(), "presentation",
                                         np.where(institution.notna(), "institution", "death"))
    priests["reference_date"] = presentation.fillna(institution).fillna(priests["Death datetime"])
    outside_window = ((priests.reference_date < RUN_START) | (priests.reference_date > DATA_CUT_OFF)).values
    print(f"Priest deaths dropped: lapse {is_lapse.sum()}, institution before presentation "
          f"{institution_before_presentation.sum()}, outside window "
          f"{(outside_window & ~is_lapse & ~institution_before_presentation).sum()}")
    kept = priests[~(is_lapse | institution_before_presentation | outside_window)].reset_index(drop=True)
    matched = match_nearest(regions, kept.latitude, kept.longitude)
    return pd.DataFrame({
        "name": kept.name, "latitude": kept.latitude, "longitude": kept.longitude,
        "reference_type": kept.reference_type, "reference_date": kept.reference_date,
        "region_name": matched.name, "region_population": matched.population,
        "region_priests": matched.priests, "match_distance_km": matched.distance_km.round(4),
    })


def main():
    world_path, analyse_data_directory, raw_priest_path = sys.argv[1:4]
    regions = read_regions(world_path)
    courts = court_roll_targets(regions, analyse_data_directory)
    courts.to_csv(DATA_DIRECTORY / "court-roll-targets.csv", index=False)
    print(f"Court roll Targets: {len(courts)} at {courts.region_name.nunique()} Regions "
          f"({courts.mdr_id.nunique()} manors), {courts.kind.value_counts().to_dict()}")
    priests = priest_death_targets(regions, analyse_data_directory, raw_priest_path)
    priests.to_csv(DATA_DIRECTORY / "priest-death-targets.csv", index=False)
    print(f"Priest deaths: {len(priests)} at {priests.region_name.nunique()} Regions, "
          f"{priests.reference_type.value_counts().to_dict()}")


if __name__ == "__main__":
    main()
