"""Invent the `relatives` network (plans/covid-household-visits.md) and add it to a copy of the world.

    python build_relatives.py link WORLD_H5 WORLD_DIR OUT_DIR [--seed 2020]
    python build_relatives.py write WORLD_H5 OUT_DIR NEW_WORLD_H5

WORLD_DIR holds the arrays written by extract_visit_world.py. `link` writes the network to OUT_DIR as CSR arrays indexed by
person id (relatives_start.npy, relatives.npy) and prints how it compares with its sources. `write` copies the world and adds
the person property `relatives`; JUNE2 reads any list-valued person property as a network. The original is only read.

Only parents and their adult children living in different households are linked. Grandchildren aged 10-17 are in their
grandparents' lists, but have none themselves, so they can be guests and never host."""
import argparse
import multiprocessing as mp
import shutil
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree

HOUSEHOLD = 9  # index into the world's venue types
# ONS ad hoc 12685 (Understanding Society wave 9, England 2017-18): % of all adults by travel time to a mother living
# elsewhere: under 15 min, 15-30 min, 30-60 min, 1-2 h, over 2 h. A further 3.7% have a mother abroad
TRAVEL_SHARES = np.array([14.9, 7.7, 4.7, 4.2, 7.2]) / 100
ABROAD = 0.037
BANDS_KM = np.array([0, 8, 25, 60, 150, 500])  # [GUESS] distances for those travel times
# ONS, Childbearing for women born in different years 2020, women born in 1949: 13% no children, 13% one, 44% two, 30%
# three or more. How the last group splits into 3, 4 and 5 is a [GUESS]
CHILDREN = np.array([0.13, 0.13, 0.44, 0.19, 0.08, 0.03])
GAP_MEAN, GAP_SD, GAP_MIN, GAP_MAX = 28, 5.5, 20, 40  # [GUESS] years between parent and child
SURVIVAL_SCALE = 7.0  # [GUESS] years: how gradually mothers die as their children age
COUPLE_GAP = 15  # [GUESS] adults of one home this close in age count as a couple
ROUNDS = 80
# From this distance on, areas are drawn by how many possible parents live there. Drawing points evenly over the land instead
# fills the homes of sparsely populated areas and leaves children unplaced. Too few such draws land in the shorter bands, so
# those use points, and the band just below this distance alternates between the two
BY_PEOPLE_KM = 60
EARTH_KM = 6371.0


def lives_with(age, home, people, low, high):
    """For each of `people`, how many others of their home are between `low` and `high` years older (or younger, if < 0)."""
    ages = np.minimum(age.astype(np.int64), 127)
    key = np.sort(home[home >= 0].astype(np.int64) * 512 + ages[home >= 0] + 128)
    base = home[people].astype(np.int64) * 512 + ages[people] + 128
    return np.searchsorted(key, base + high, "right") - np.searchsorted(key, base + low, "left")


def chance_of_parent(age, eligible, adults):
    """P(a mother living elsewhere in GB) by age: a logistic whose midpoint makes the whole adult share match the survey."""
    counts = np.bincount(age[eligible], minlength=128)
    in_gb = TRAVEL_SHARES.sum() / (TRAVEL_SHARES.sum() + ABROAD)
    target = TRAVEL_SHARES.sum() * adults

    def curve(midpoint):
        return in_gb / (1 + np.exp((np.arange(128) - midpoint) / SURVIVAL_SCALE))

    low, high = 0.0, 127.0
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (middle, high) if counts @ curve(middle) < target else (low, middle)
    return curve(low), low


def unit_vectors(latitude, longitude):
    latitude, longitude = np.radians(latitude), np.radians(longitude)
    return np.stack([np.cos(latitude) * np.cos(longitude), np.cos(latitude) * np.sin(longitude), np.sin(latitude)], 1)


def distance_km(a, b):
    return EARTH_KM * 2 * np.arcsin(np.clip(np.linalg.norm(a - b, axis=1) / 2, 0, 1))


def link(age, home, unit, latitude, longitude, rng, workers=8):
    """(children, parents, partners, kilometres) of the links. `home` is -1 outside households; `unit` indexes the
    coordinates. `partners` is the other parent in the same home, or -1."""
    adults = np.flatnonzero(age >= 18)
    eligible = adults[home[adults] >= 0]
    eligible = eligible[lives_with(age, home, eligible, GAP_MIN, GAP_MAX) == 0]
    chance, midpoint = chance_of_parent(age, eligible, len(adults))
    children = eligible[rng.random(len(eligible)) < chance[age[eligible]]]
    print(f"{len(adults)} adults, {len(eligible)} in households without a possible parent, {len(children)} get a parental "
          f"home; half of mothers are dead at a child's age of {midpoint:.1f}")

    # Who can be chosen as a parent, sorted by area and age, and how many children each home has left to place
    anchors = np.flatnonzero((age >= 18 + GAP_MIN) & (home >= 0) & np.isfinite(latitude[unit]))
    key = unit[anchors].astype(np.int64) * 128 + np.minimum(age[anchors], 127)
    order = np.argsort(key)
    anchors, key = anchors[order], key[order]
    places = np.unique(unit[anchors])
    tree = cKDTree(unit_vectors(latitude[places], longitude[places]))
    homes = home.max() + 1
    room = rng.choice(len(CHILDREN), homes, p=CHILDREN).astype(np.int16)
    at_home = np.zeros(homes, np.int16)
    np.maximum.at(at_home, home[anchors], np.minimum(lives_with(age, home, anchors, -GAP_MAX, -GAP_MIN), 99).astype(np.int16))
    room = np.maximum(room - at_home, 0)
    print(f"homes of people aged {18 + GAP_MIN}+ have room for {room[np.unique(home[anchors])].sum()} children elsewhere")

    band = rng.choice(len(TRAVEL_SHARES), len(children), p=TRAVEL_SHARES / TRAVEL_SHARES.sum())
    parent, km = np.full(len(children), -1, np.int64), np.zeros(len(children), np.float32)
    left = np.flatnonzero(np.isfinite(latitude[unit[children]]))
    for round_number in range(ROUNDS):
        if not len(left):
            break
        child = children[left]
        low, high = BANDS_KM[band[left]], BANDS_KM[band[left] + 1]
        reach, bearing = rng.uniform(low, high), rng.uniform(0, 2 * np.pi, len(left))
        origin_latitude, origin_longitude = latitude[unit[child]], longitude[unit[child]]
        to_latitude = origin_latitude + np.degrees(reach * np.cos(bearing) / EARTH_KM)
        to_longitude = origin_longitude + np.degrees(reach * np.sin(bearing) / EARTH_KM / np.cos(np.radians(origin_latitude)))
        by_people = (low >= BY_PEOPLE_KM) | ((high == BY_PEOPLE_KM) & (round_number % 2 == 0))
        place = unit[anchors[rng.integers(0, len(anchors), len(left))]]
        _, nearest = tree.query(unit_vectors(to_latitude[~by_people], to_longitude[~by_people]), workers=workers)
        place[~by_people] = places[nearest]
        actual = distance_km(unit_vectors(origin_latitude, origin_longitude),
                             unit_vectors(latitude[place], longitude[place]))
        gap = np.rint(rng.normal(GAP_MEAN, GAP_SD, len(left)))
        # Someone of that area within two years of the wanted age
        wanted = np.clip(age[child] + np.clip(gap, GAP_MIN, GAP_MAX), 0, 127).astype(np.int64)
        first = np.searchsorted(key, place.astype(np.int64) * 128 + np.maximum(wanted - 2, age[child] + GAP_MIN), "left")
        last = np.searchsorted(key, place.astype(np.int64) * 128 + np.minimum(wanted + 2, np.minimum(age[child].astype(np.int64) + GAP_MAX, 127)), "right")
        found = (last > first) & (gap >= GAP_MIN) & (gap <= GAP_MAX) & (actual >= low) & (actual <= high)
        pick = anchors[np.minimum(first + (rng.random(len(left)) * (last - first)).astype(np.int64), len(anchors) - 1)]
        found &= home[pick] != home[child]
        # Homes take children in random order until they are full
        rows = np.flatnonzero(found)
        rows = rows[rng.permutation(len(rows))]
        rows = rows[np.argsort(home[pick[rows]], kind="stable")]
        where = home[pick[rows]]
        rank = np.arange(len(rows)) - np.searchsorted(where, where, "left")
        rows = rows[rank < room[where]]
        np.subtract.at(room, home[pick[rows]], 1)
        parent[left[rows]], km[left[rows]] = pick[rows], actual[rows]
        left = left[parent[left] < 0]
        if round_number % 10 == 9:
            print(f"  round {round_number + 1}: {len(left)} children still without a parental home", flush=True)
    placed = parent >= 0
    print(f"{placed.mean():.4f} of them placed")
    for k, share in enumerate(TRAVEL_SHARES / TRAVEL_SHARES.sum()):
        print(f"  {BANDS_KM[k]}-{BANDS_KM[k + 1]} km: wanted {share:.3f}, placed {(band[placed] == k).mean():.3f}; "
              f"{placed[band == k].mean():.3f} of the band placed")
    children, parent, km = children[placed], parent[placed], km[placed]
    return children, parent, partners_of(age, home, children, parent), km


def partners_of(age, home, children, parents):
    """The other parent: whoever of the parent's home is nearest to them in age, within COUPLE_GAP years and the age gap limits."""
    members = np.flatnonzero((home >= 0) & (age >= 18 + GAP_MIN))
    members = members[np.lexsort((age[members], home[members]))]
    where = np.empty(len(age), np.int64)
    where[members] = np.arange(len(members))
    ages = age.astype(np.int64)
    best, best_gap = np.full(len(parents), -1, np.int64), np.full(len(parents), COUPLE_GAP + 1)
    for step in (-1, 1):
        at = where[parents] + step
        inside = (at >= 0) & (at < len(members))
        other = members[np.clip(at, 0, len(members) - 1)]
        apart, gap = np.abs(ages[other] - ages[parents]), ages[other] - ages[children]
        better = inside & (home[other] == home[parents]) & (apart < best_gap) & (gap >= GAP_MIN) & (gap <= GAP_MAX)
        best[better], best_gap[better] = other[better], apart[better]
    return best


def network(age, home, children, parents, partners):
    """CSR lists: adult children and their parents are in each other's lists; 10-17s of the child's home are in the parents'."""
    has = partners >= 0
    child = np.concatenate([children, children[has]])
    parent = np.concatenate([parents, partners[has]])
    teens = np.flatnonzero((age >= 10) & (age < 18) & (home >= 0))
    teens = teens[np.argsort(home[teens])]
    first, last = np.searchsorted(home[teens], home[child], "left"), np.searchsorted(home[teens], home[child], "right")
    count = last - first
    offset = np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count)
    teen, grandparent = teens[np.repeat(first, count) + offset], np.repeat(parent, count)
    # Two adults of one home can share a parental home only by chance, but a teenager must still be listed once
    n = len(age)
    pairs = np.unique(np.concatenate([child * n + parent, parent * n + child, grandparent * n + teen]))
    owner, other = pairs // n, pairs % n
    return np.concatenate([[0], np.cumsum(np.bincount(owner, minlength=n))]), other.astype(np.int32)


def report(age, home, start, relatives, children, parents, km):
    size, in_household = np.diff(start), home >= 0
    gap = age[parents].astype(int) - age[children]
    print(f"age gap: mean {gap.mean():.1f}, quartiles {np.percentile(gap, [25, 50, 75])}; "
          f"distance: median {np.median(km):.1f} km; {len(relatives)} entries")
    print("  age       has relatives  mean list  linked as a child")
    linked = np.zeros(len(age), bool)
    linked[children] = True
    for low in (10, 18, 25, 35, 45, 55, 65, 75, 85):
        high = {10: 18, 18: 25, 85: 128}.get(low, low + 10)
        group = (age >= low) & (age < high) & in_household
        if group.any():
            print(f"  {low:3}-{high - 1:3} {np.mean(size[group] > 0):14.3f} {size[group].mean():10.2f} {linked[group].mean():14.3f}")


def _text(bounds):
    low, high = bounds
    flat = RELATIVES[START[low]:START[high]].tolist()
    cuts = (START[low:high + 1] - START[low]).tolist()
    return [str(flat[a:b]).encode() for a, b in zip(cuts, cuts[1:])]


def write(world, out, new_world, workers=8, chunk=200_000):
    import h5py
    global START, RELATIVES
    START, RELATIVES = np.load(out / "relatives_start.npy"), np.load(out / "relatives.npy")
    if new_world.exists():
        raise SystemExit(f"{new_world} exists")
    partial = new_world.with_name(new_world.name + ".partial")
    shutil.copyfile(world, partial)
    with h5py.File(partial, "r+") as f:
        ids, like = f["population/ids"][:], f["population/properties/friendships"]
        data = f["population/properties"].create_dataset("relatives", like.shape, like.dtype, chunks=like.chunks,
                                                          compression=like.compression, shuffle=like.shuffle)
        n = len(ids)
        if len(START) != n + 1:
            raise SystemExit("the network is for another world")
        # Text is made in id order, which is close to file order, then put in file order
        with mp.get_context("fork").Pool(workers) as pool:
            text = np.empty(n, object)
            for low, part in zip(range(0, n, chunk), pool.imap(_text, [(a, min(a + chunk, n)) for a in range(0, n, chunk)])):
                text[low:low + len(part)] = part
        for low in range(0, n, 1_000_000):
            data[low:low + 1_000_000] = text[ids[low:low + 1_000_000]]
        # Read back a sample against the arrays
        for low in np.linspace(0, n - min(n, 1000), 20).astype(int):
            for person, value in zip(ids[low:low + 1000], data[low:low + 1000]):
                assert value == str(RELATIVES[START[person]:START[person + 1]].tolist()).encode(), person
    partial.rename(new_world)
    print(f"wrote {new_world}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    one = sub.add_parser("link")
    one.add_argument("world", type=Path)
    one.add_argument("arrays", type=Path)
    one.add_argument("out", type=Path)
    one.add_argument("--seed", type=int, default=2020)
    two = sub.add_parser("write")
    two.add_argument("world", type=Path)
    two.add_argument("out", type=Path)
    two.add_argument("new_world", type=Path)
    for p in (one, two):
        p.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    if args.mode == "write":
        write(args.world, args.out, args.new_world, args.workers)
    else:
        import h5py
        age, home = np.load(args.arrays / "age.npy"), np.load(args.arrays / "home.npy")
        home = np.where(np.load(args.arrays / "home_type.npy") == HOUSEHOLD, home, -1)
        with h5py.File(args.world, "r") as f:
            geo = f["geography/ids"][:]
            latitude, longitude = np.full(geo.max() + 1, np.nan), np.full(geo.max() + 1, np.nan)
            latitude[geo], longitude[geo] = f["geography/latitudes"][:], f["geography/longitudes"][:]
            unit = np.empty(len(age), np.int32)
            unit[f["population/ids"][:]] = f["population/geo_unit_ids"][:]
        children, parents, partners, km = link(age, home, unit, latitude, longitude, np.random.default_rng(args.seed), args.workers)
        start, relatives = network(age, home, children, parents, partners)
        report(age, home, start, relatives, children, parents, km)
        args.out.mkdir(parents=True, exist_ok=True)
        np.save(args.out / "relatives_start.npy", start)
        np.save(args.out / "relatives.npy", relatives)
