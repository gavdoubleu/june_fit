"""Build the per-person Region lookup the COVID Evaluator places deaths with, from the gb_2020 world file.

One-off: run again only for a new world. Each person's Region is the level-0 geo unit (XLGU) above
their home geo unit (`population/geo_unit_ids`, walked up `geography/parent_ids`). Region code = the
level-0 unit's position among the level-0 ids, which must be contiguous; for gb_2020 that is
id − 244204. The lookup is an int8 code per person, indexed by person id: `population/ids` is a
permutation of 0…num_people − 1 and not in row order, so codes are scattered by id, never by row.

Writes:
- OUT (default /nobackup/klcn31/covid_fit/gb_2020/region-lookup.npz): `region` (int8, −1 where
  unassigned, which a full world never leaves) plus the world's path, full sha256 (for the record) and
  fingerprint (root attributes creation_timestamp, num_people, num_geo_units, MAY_version), which the
  Evaluator checks each run's world against;
- region-codes.csv beside this script: code, region (the world's name for the unit, which matches
  the Targets' Region names), geo_unit_id;
- a symlink region-lookup.npz beside this script pointing at OUT (gitignored), unless OUT is there.

Usage (needs h5py, numpy):
    python build_region_lookup.py WORLD_H5 [--out OUT] [--skip-sha256]
"""
import argparse
import csv
import hashlib
import sys
from pathlib import Path

import h5py
import numpy as np

DATA_DIRECTORY = Path(__file__).resolve().parent
DEFAULT_OUT = Path("/nobackup/klcn31/covid_fit/gb_2020/region-lookup.npz")
REGION_CODES_FILE = "region-codes.csv"
REGION_LOOKUP_FILE = "region-lookup.npz"
FINGERPRINT_ATTRIBUTES = ("creation_timestamp", "num_people", "num_geo_units", "MAY_version")
HASH_CHUNK_BYTES = 64 * 1024 * 1024


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def as_text(value):
    return value.decode() if isinstance(value, bytes) else str(value)


def top_level_units(ids, levels, parent_ids):
    """Level-0 ancestor id of every geo unit (`geography/ids` must equal the row index)."""
    if not np.array_equal(ids, np.arange(ids.size)):
        raise ValueError("geography/ids is not the row index; this builder indexes units by id")
    ancestor = ids.astype(np.int64)
    for _ in range(int(levels.max()) + 1):
        parent = parent_ids[ancestor]
        ancestor = np.where(parent >= 0, parent, ancestor)
    if np.any(levels[ancestor] != 0):
        raise ValueError("some geo units have no level-0 ancestor")
    return ancestor


def build_lookup(world):
    """(region code per person id, [(code, name, geo unit id)]) from an open world file."""
    ids = world["geography/ids"][:]
    levels = world["geography/levels"][:]
    top = top_level_units(ids, levels, world["geography/parent_ids"][:])
    top_ids = np.flatnonzero(levels == 0)
    if not np.array_equal(top_ids, np.arange(top_ids[0], top_ids[0] + top_ids.size)):
        raise ValueError(f"level-0 geo unit ids {top_ids} are not contiguous")
    if top_ids.size > np.iinfo(np.int8).max:
        raise ValueError(f"{top_ids.size} level-0 units don't fit an int8 code")
    names = world["metadata/names/geography"]
    regions = [(code, as_text(names[unit]), int(unit)) for code, unit in enumerate(top_ids)]

    person_ids = world["population/ids"][:].astype(np.int64)
    homes = world["population/geo_unit_ids"][:]
    if person_ids.min(initial=0) < 0 or np.unique(person_ids).size != person_ids.size:
        raise ValueError("population/ids are not distinct non-negative ids")
    lookup = np.full(int(person_ids.max(initial=-1)) + 1, -1, dtype=np.int8)
    lookup[person_ids] = (top[homes] - top_ids[0]).astype(np.int8)
    return lookup, regions


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("world", type=Path, help="world file (HDF5)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="where to write the lookup")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIRECTORY,
                        help="where region-codes.csv and the lookup's symlink go")
    parser.add_argument("--skip-sha256", action="store_true", help="record no sha256 (tests only)")
    arguments = parser.parse_args(argv)
    world_path = arguments.world.resolve()

    with h5py.File(world_path, "r") as world:
        fingerprint = {name: as_text(world.attrs[name]) for name in FINGERPRINT_ATTRIBUTES}
        lookup, regions = build_lookup(world)
    if int(fingerprint["num_people"]) != lookup.size:
        print(f"warning: {lookup.size} person ids but num_people {fingerprint['num_people']}", file=sys.stderr)
    unassigned = int(np.count_nonzero(lookup < 0))
    if unassigned:
        print(f"warning: {unassigned} person ids in 0…{lookup.size - 1} have no Region", file=sys.stderr)
    world_sha256 = "" if arguments.skip_sha256 else sha256_of(world_path)

    out = arguments.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out, region=lookup, world_path=str(world_path), world_sha256=world_sha256,
                        **fingerprint)
    data_dir = arguments.data_dir.resolve()
    with open(data_dir / REGION_CODES_FILE, "w", newline="") as codes_file:
        writer = csv.writer(codes_file, lineterminator="\n")
        writer.writerow(["code", "region", "geo_unit_id"])
        writer.writerows(regions)
    link = data_dir / REGION_LOOKUP_FILE
    if link != out:
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(out)

    counts = np.bincount(lookup[lookup >= 0], minlength=len(regions))
    print(f"wrote {out} ({lookup.size} people) for {world_path}, sha256 {world_sha256 or '(skipped)'}")
    for code, name, unit in regions:
        print(f"  {code:2d} {name:26s} geo unit {unit}: {counts[code]} people")
    return 0


if __name__ == "__main__":
    sys.exit(main())
