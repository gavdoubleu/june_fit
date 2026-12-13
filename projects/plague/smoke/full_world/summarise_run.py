"""Summarise one plague smoke run on the lay-subsidies world.

Usage: python summarise_run.py <run_dir> <world.h5> [--start 1348-06-01]
Reads <run_dir>/simulation_events.h5. Prints totals, infections by mode,
deaths by month, spread (northmost settlement with a death, distance from
Weymouth) and where travellers died.
"""
import argparse
import datetime
import math

import h5py
import numpy as np

WEYMOUTH_LATITUDE, WEYMOUTH_LONGITUDE = 50.6203, -2.4510


def distance_km(latitude, longitude):
    """Great-circle distance from Weymouth."""
    lat1, lon1 = math.radians(WEYMOUTH_LATITUDE), math.radians(WEYMOUTH_LONGITUDE)
    lat2, lon2 = np.radians(latitude), np.radians(longitude)
    half_chord = (np.sin((lat2 - lat1) / 2) ** 2
                  + math.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    return 2 * 6371.0 * np.arcsin(np.sqrt(half_chord))


def decode(values):
    return [value.decode() if isinstance(value, bytes) else str(value) for value in values]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir")
    parser.add_argument("world")
    parser.add_argument("--start", default="1348-06-01")
    arguments = parser.parse_args()
    start_date = datetime.date.fromisoformat(arguments.start)

    with h5py.File(arguments.world, "r") as world:
        geo_ids = world["geography/ids"][:]
        geo_latitudes = world["geography/latitudes"][:]
        geo_longitudes = world["geography/longitudes"][:]
        geo_names = decode(world["metadata/names/geography"][:])
        venue_ids = world["venues/ids"][:]
        venue_types = world["venues/types"][:]
        venue_is_residence = world["venues/is_residence"][:]
        venue_type_names = decode(world["metadata/registries/venue_types"][:])
        population = len(world["population/ids"])
    geo_index = {geo_id: index for index, geo_id in enumerate(geo_ids)}
    venue_order = np.argsort(venue_ids)

    with h5py.File(f"{arguments.run_dir}/simulation_events.h5", "r") as events:
        infections = events["events/infections"][:]
        deaths = events["events/deaths"][:]
        people = events["lookups/people"][:]
        registries = events["metadata/registries"]
        # Order of the modes in disease_plague.yaml; the output has no registry.
        mode_names = (decode(registries["transmission_modes"][:])
                      if "transmission_modes" in registries
                      else ["animal_bite", "respiratory", "rat_flea_bite"])

    print(f"population {population:,}")
    print(f"infections (incl. seeds) {len(infections):,}")
    print(f"deaths {len(deaths):,} ({100 * len(deaths) / population:.2f} %)")
    mode_counts = np.bincount(infections["transmission_mode_index"])
    for mode_index, count in enumerate(mode_counts):
        if count:
            name = mode_names[mode_index] if mode_names and mode_index < len(mode_names) else mode_index
            print(f"  mode {name}: {count:,}")
    source_counts = np.bincount(infections["source"])
    source_names = ["person", "fomite", "rats", "seed"]  # InfectionSource enum
    print("  by source:", {source_names[index]: int(count)
                           for index, count in enumerate(source_counts) if count})

    weekly_infections = np.bincount((infections["time"] // 7).astype(int))
    print("weekly infections:", weekly_infections.tolist())

    person_order = np.argsort(people["person_id"])
    death_rows = person_order[np.searchsorted(people["person_id"][person_order], deaths["person_id"])]
    death_geo = people["geo_unit_id"][death_rows]
    death_months = [(start_date + datetime.timedelta(days=float(time))).strftime("%Y-%m")
                    for time in deaths["time"]]
    months, month_counts = np.unique(death_months, return_counts=True)
    print("deaths by month:")
    for month, count in zip(months, month_counts):
        month_mask = np.array(death_months) == month
        month_geo = np.unique(death_geo[month_mask])
        latitudes = geo_latitudes[[geo_index[geo_id] for geo_id in month_geo]]
        longitudes = geo_longitudes[[geo_index[geo_id] for geo_id in month_geo]]
        print(f"  {month}: {count:,} deaths, {len(month_geo):,} settlements, "
              f"north to {latitudes.max():.2f}, max {distance_km(latitudes, longitudes).max():.0f} km")

    death_settlements, settlement_deaths = np.unique(death_geo, return_counts=True)
    rows = [geo_index[geo_id] for geo_id in death_settlements]
    latitudes, longitudes = geo_latitudes[rows], geo_longitudes[rows]
    distances = distance_km(latitudes, longitudes)
    print(f"settlements with a death {len(death_settlements):,}; max in one {settlement_deaths.max():,}")
    northmost = int(np.argmax(latitudes))
    print(f"northmost: {geo_names[rows[northmost]]} lat {latitudes[northmost]:.2f}; "
          f"farthest {distances.max():.0f} km; median {np.median(distances):.0f} km")
    for limit in (25, 50, 100, 200):
        print(f"  settlements with a death beyond {limit} km: {(distances > limit).sum():,}")

    schedule_types = decode(people["schedule_type"][death_rows])
    venue_rows = venue_order[np.searchsorted(venue_ids[venue_order], deaths["venue_id"])]
    for schedule_type in sorted(set(schedule_types)):
        mask = np.array(schedule_types) == schedule_type
        types = [venue_type_names[venue_types[row]] for row in venue_rows[mask]]
        names, counts = np.unique(types, return_counts=True)
        away = int((~venue_is_residence[venue_rows[mask]]).sum())
        print(f"deaths of {schedule_type}: {mask.sum():,}, not at a residence {away:,};",
              dict(zip(names.tolist(), counts.tolist())))


if __name__ == "__main__":
    main()
