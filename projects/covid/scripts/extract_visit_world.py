"""Pull what the Household visit measurements need out of a world file, as .npy files indexed by person id.

    python extract_visit_world.py WORLD_H5 OUT_DIR [WORKERS]

Writes age (uint8), home (int32 venue id, -1 if none), home_type (uint8 index into the world's venue types),
has_primary (bool), work_mode (uint8, see WORK_MODES), and friendships as CSR: friends_start (int64, n + 1) and friends (int32)."""
import multiprocessing as mp
import sys
from pathlib import Path

import h5py
import numpy as np

ACTIVITIES = "activity_mappings/activity_map"
PEOPLE_CHUNK, ACTIVITY_CHUNK = 500_000, 10_000_000
WORK_MODES = [b"", b"Normal", b"Hybrid", b"From_Home", b"Other"]


def activity_chunk(start):
    """(people, venues) of the residence rows and the people of the primary_activity rows, for one range of rows."""
    with h5py.File(WORLD, "r") as f:
        rows = f[f"{ACTIVITIES}/activity_data"][start:start + ACTIVITY_CHUNK]
    residence = rows[rows[:, 1] == RESIDENCE]
    return residence[:, 0], residence[:, 2], np.unique(rows[rows[:, 1] == PRIMARY, 0])


def people_chunk(start):
    """Ids, ages, work modes, friend counts and all friends in order, for one range of people."""
    with h5py.File(WORLD, "r") as f:
        ids = f["population/ids"][start:start + PEOPLE_CHUNK]
        ages = f["population/ages"][start:start + PEOPLE_CHUNK]
        lists = f["population/properties/friendships"][start:start + PEOPLE_CHUNK]
        modes = f["population/properties/work_mode"][start:start + PEOPLE_CHUNK]
    inner = [x.strip(b"[] ") for x in lists]
    counts = np.array([x.count(b",") + 1 if x else 0 for x in inner], dtype=np.int64)
    flat = np.array(b",".join(x for x in inner if x).split(b","), dtype=np.int32) if counts.any() else np.empty(0, np.int32)
    assert len(flat) == counts.sum()
    return ids, ages, np.array([WORK_MODES.index(x) for x in modes], np.uint8), counts, flat


if __name__ == "__main__":
    WORLD, out = sys.argv[1], Path(sys.argv[2])
    workers = int(sys.argv[3]) if len(sys.argv) > 3 else 8
    out.mkdir(parents=True, exist_ok=True)
    with h5py.File(WORLD, "r") as f:
        n, rows = len(f["population/ids"]), len(f[f"{ACTIVITIES}/activity_data"])
        names = [x.decode() for x in f[f"{ACTIVITIES}/activity_names"][:]]
        venue_ids, venue_types = f["venues/ids"][:], f["venues/types"][:]
    RESIDENCE, PRIMARY = names.index("residence"), names.index("primary_activity")

    age, work_mode, count = np.zeros(n, np.uint8), np.zeros(n, np.uint8), np.zeros(n, np.int64)
    home, has_primary = np.full(n, -1, np.int32), np.zeros(n, bool)
    seen, pieces = np.zeros(n, bool), []
    with mp.get_context("fork").Pool(workers) as pool:
        people = pool.imap(people_chunk, range(0, n, PEOPLE_CHUNK))
        activities = pool.imap_unordered(activity_chunk, range(0, rows, ACTIVITY_CHUNK))
        for ids, ages, modes, counts, flat in people:
            seen[ids] = True  # an id outside 0..n-1 raises
            age[ids], work_mode[ids], count[ids] = ages.astype(np.uint8), modes, counts
            pieces.append((ids, counts, flat))
        assert seen.all(), "person ids are not 0..n-1"
        for ids, venues, primary in activities:
            home[ids[::-1]] = venues[::-1]  # the first listed residence wins within a chunk
            has_primary[primary] = True

    start = np.concatenate([[0], np.cumsum(count)])
    friends = np.empty(start[-1], np.int32)
    for ids, counts, flat in pieces:
        offset = np.repeat(np.cumsum(counts) - counts, counts)
        friends[np.repeat(start[ids], counts) + np.arange(len(flat)) - offset] = flat

    type_of = np.full(venue_ids.max() + 1, 255, np.uint8)
    type_of[venue_ids] = venue_types
    home_type = np.where(home >= 0, type_of[home], 255).astype(np.uint8)
    for name, array in dict(age=age, home=home, home_type=home_type, has_primary=has_primary, work_mode=work_mode,
                            friends_start=start, friends=friends).items():
        np.save(out / f"{name}.npy", array)
    print(f"{n} people, {len(friends)} friendship entries, {np.mean(home >= 0):.4f} with a residence, "
          f"{np.mean(has_primary):.3f} with a primary activity")
