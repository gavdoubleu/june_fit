"""build_relatives.py on a small synthetic world: couples, lone adults and families over a grid of areas."""
import importlib.util
import sys
from pathlib import Path

import h5py
import numpy as np
import pytest

spec = importlib.util.spec_from_file_location("build_relatives", Path(__file__).parents[1] / "scripts/build_relatives.py")
br = importlib.util.module_from_spec(spec)
sys.modules["build_relatives"] = br  # so that worker processes can find its functions
spec.loader.exec_module(br)


@pytest.fixture(scope="module")
def world():
    rng = np.random.default_rng(1)
    side = 40
    latitude, longitude = (g.ravel() for g in np.meshgrid(np.linspace(51, 55, side), np.linspace(-3, 0, side)))
    age, home, unit = [], [], []
    for h in range(60_000):
        first = int(rng.integers(20, 95))
        ages = [first] + ([max(18, first + int(rng.integers(-4, 5)))] if rng.random() < 0.6 else [])
        if 30 < first < 50:
            ages += [int(a) for a in rng.integers(0, 18, rng.integers(0, 3))]
        age += ages
        home += [h if rng.random() < 0.97 else -1] * len(ages)
        unit += [int(rng.integers(side * side))] * len(ages)
    age, home, unit = np.array(age, np.uint8), np.array(home, np.int32), np.array(unit, np.int32)
    links = br.link(age, home, unit, latitude, longitude, np.random.default_rng(2), workers=2)
    return age, home, links, br.network(age, home, *links[:3])


def test_links(world):
    age, home, (children, parents, partners, km), _ = world
    ages = age.astype(int)
    assert len(children) > 1000
    assert len(np.unique(children)) == len(children)  # one parental home each
    for p, c in ((parents, children), (partners[partners >= 0], children[partners >= 0])):
        gap = ages[p] - ages[c]
        assert gap.min() >= br.GAP_MIN and gap.max() <= br.GAP_MAX
        assert (home[p] != home[c]).all() and (home[p] >= 0).all()
    both = partners >= 0
    assert both.any() and (home[partners[both]] == home[parents[both]]).all() and (partners != parents).all()
    assert np.bincount(home[parents]).max() <= len(br.CHILDREN) - 1


def test_distances_with_uneven_population():
    """Most people live in a few towns, so homes in the sparse areas between them fill up early."""
    rng = np.random.default_rng(4)
    side = 40
    latitude, longitude = (g.ravel() for g in np.meshgrid(np.linspace(51, 55, side), np.linspace(-3, 0, side)))
    weight = np.ones(side * side)
    for town in rng.choice(side * side, 12, replace=False):
        weight[br.distance_km(br.unit_vectors(latitude, longitude),
                              br.unit_vectors(latitude[[town]], longitude[[town]])) < 20] = 2000
    homes = 100_000
    age = rng.integers(20, 95, homes).astype(np.uint8)
    unit = rng.choice(side * side, homes, p=weight / weight.sum()).astype(np.int32)
    _, _, _, km = br.link(age, np.arange(homes, dtype=np.int32), unit, latitude, longitude, np.random.default_rng(5), workers=2)
    placed = np.histogram(km, br.BANDS_KM)[0] / len(km)
    assert np.abs(placed - br.TRAVEL_SHARES / br.TRAVEL_SHARES.sum()).max() < 0.01


def test_network(world):
    age, home, (children, parents, partners, _), (start, relatives) = world
    owner = np.repeat(np.arange(len(age)), np.diff(start))
    assert (age[owner] >= 18).all() and (age[relatives] >= 10).all()
    pairs = set(zip(owner.tolist(), relatives.tolist()))
    assert len(pairs) == len(relatives)
    assert all((b, a) in pairs for a, b in pairs if age[b] >= 18)
    teens = [(a, b) for a, b in pairs if age[b] < 18]
    assert teens
    child_homes = {}
    for c, p, q in zip(children, parents, partners):
        child_homes.setdefault(int(p), set()).add(int(home[c]))
        child_homes.setdefault(int(q), set()).add(int(home[c]))
    assert all(int(home[b]) in child_homes[a] for a, b in teens)


def test_write(world, tmp_path):
    age, _, _, (start, relatives) = world
    ids = np.random.default_rng(3).permutation(len(age))
    with h5py.File(tmp_path / "world.h5", "w") as f:
        f["population/ids"] = ids
        f.create_dataset("population/properties/friendships", (len(ids),), h5py.string_dtype(), chunks=(1000,),
                         compression="gzip", shuffle=True)[:] = "[]"
    np.save(tmp_path / "relatives_start.npy", start)
    np.save(tmp_path / "relatives.npy", relatives)
    br.write(tmp_path / "world.h5", tmp_path, tmp_path / "new.h5", workers=2, chunk=7000)
    with h5py.File(tmp_path / "new.h5") as f, h5py.File(tmp_path / "world.h5") as old:
        assert "relatives" not in old["population/properties"]
        text = f["population/properties/relatives"][:]
    for row in range(0, len(ids), 37):
        assert text[row].decode() == str(relatives[start[ids[row]]:start[ids[row] + 1]].tolist())
