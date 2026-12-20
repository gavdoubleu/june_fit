"""visit_rates.py: one day's visits on a small synthetic world keep JUNE2's rules."""
import importlib.util
import re
from pathlib import Path

import numpy as np
import pytest

spec = importlib.util.spec_from_file_location("visit_rates", Path(__file__).parents[1] / "scripts/visit_rates.py")
vr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vr)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    path, rng, n = tmp_path_factory.mktemp("world"), np.random.default_rng(1), 30_000
    age = rng.integers(0, 90, n).astype(np.uint8)
    arrays = dict(age=age, home=(np.arange(n) // 3).astype(np.int32), home_type=np.full(n, 9, np.uint8),
                  has_primary=(age > 4) & (age < 65) & (rng.random(n) < 0.8), work_mode=np.zeros(n, np.uint8))
    for name, low in (("friends", 0), ("relatives", 18)):
        degree = np.where(age >= low, rng.integers(0, 6, n), 0)
        arrays[f"{name}_start"] = np.concatenate([[0], np.cumsum(degree)])
        arrays[name] = rng.integers(0, n, degree.sum()).astype(np.int32)
    for name, array in arrays.items():
        np.save(path / f"{name}.npy", array)
    return vr.World(path, path)


@pytest.mark.parametrize("day", ["weekday", "weekend"])
def test_rules(world, day):
    rng = np.random.default_rng(2)
    meetings = vr.draw_meetings(world, day, rng)
    rates = {kind: {"none": 0.3, "primary": 0.2} for kind in vr.KINDS}
    visits = vr.propose(world, day, rates, meetings, rng)
    hosts, guests, slots = (np.concatenate([visits[k][i] for k in vr.KINDS]) for i in range(3))
    assert all(len(visits[k][0]) > 500 for k in vr.KINDS)
    assert len(np.unique(guests.astype(np.int64) * 8 + slots)) == len(guests)  # one visit per guest and slot
    assert not set(zip(hosts.tolist(), slots.tolist())) & set(zip(guests.tolist(), slots.tolist()))
    assert (world.age[guests] >= 10).all() and (world.age[hosts] >= 10).all()
    open_to_all = np.array([s[2] for s in vr.SLOTS[day]])
    for people in (hosts, guests):
        assert (open_to_all[slots] | ~world.has_primary[people]).all()
    for kind, (start, partners) in world.networks.items():
        h, g, s = visits[kind]
        assert all(b in partners[start[a]:start[a + 1]] for a, b in zip(h[:500], g[:500]))
        # A host gives one visit of a kind a day
        assert len(np.unique(h.astype(np.int64) * 8 + s)) == len(np.unique(h))
    people = vr.in_visits(world, day, visits, meetings, rng)
    for kind in vr.KINDS:
        assert people[kind][visits[kind][0]].all() and people[kind][visits[kind][1]].all()
    assert (people["any"] == people["family"] | people["friend"]).all()


def test_estimate_nears_targets(world, capsys):
    vr.estimate(world, 1.0, 0.5)
    last = [line for line in capsys.readouterr().out.splitlines() if "off target by" in line][-1]
    errors = [float(x) for x in re.findall(r"[-+]?[\d.]+(?=%)", last)]
    # A world this small is too noisy for estimate's own tolerance
    assert len(errors) == 4 and max(map(abs, errors)) < 8, last
