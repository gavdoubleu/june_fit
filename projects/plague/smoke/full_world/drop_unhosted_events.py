"""Write a copy of a calendar events CSV without events whose hosting
settlement has no venue of the event's venue type.

JUNE2's start-up venue check rejects such events. Smoke-run workaround only.
Usage: python drop_unhosted_events.py <world.h5> <calendar_events.csv> <out.csv>
"""
import collections
import csv
import sys

import h5py


def main(world_path, events_path, out_path):
    with h5py.File(world_path, "r") as world:
        venue_types = world["venues/types"][:]
        venue_geo_ids = world["venues/geo_unit_ids"][:]
        type_names = [name.decode() for name in world["metadata/registries/venue_types"][:]]
    types_by_settlement = collections.defaultdict(set)
    for geo_id, type_index in zip(venue_geo_ids, venue_types):
        types_by_settlement[int(geo_id)].add(type_names[type_index])

    with open(events_path) as events_file:
        rows = list(csv.DictReader(events_file))
    kept = [row for row in rows
            if row["venue_type_name"] in types_by_settlement[int(row["hosting_geo_unit_id"])]]
    for row in rows:
        if row not in kept:
            print("dropped", row["calendar_event_id"], row["date"], row["schedule_name"],
                  row["hosting_geo_unit_id"], row["venue_type_name"])
    with open(out_path, "w", newline="") as out_file:
        writer = csv.DictWriter(out_file, fieldnames=list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        writer.writerows(kept)


if __name__ == "__main__":
    main(*sys.argv[1:4])
