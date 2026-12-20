"""Share of people in Household visits per day: estimated before a run, or measured from a run's encounter log.

    python visit_rates.py estimate WORLD_DIR [--target-share 0.5]
    python visit_rates.py measure WORLD_DIR RUN_DIR

WORLD_DIR holds the arrays written by extract_visit_world.py. Rates are over people aged 15 and over, as in the UK Time
Use Survey. A person is in a visit if they host it, are a guest, or are at home while it happens there. The encounter
log holds only hosts and guests, so who else is at home is drawn here from the participation rates in
templates_second/schedules.yaml, in both modes. People meeting friends at a pub or cinema are neither at home nor free to
visit: `measure` reads them from the log, `estimate` draws them at the rates in MEETINGS. Illness and Policies are
ignored, so measure only days before the Policies start.

`estimate` finds the hosting rates (participation of household_visit) at which the shares meet the targets, times
--target-share: 1 for both kinds of visit together, 0.5 for Friend visits alone at a 50/50 split."""
import argparse
import datetime
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HYBRID, FROM_HOME = 2, 3  # WORK_MODES in extract_visit_world.py
INVITE_MEAN = 1.84
# People in visits: weekdays, weekends, and over-65s on an average day (research/covid-household-visits-evidence.md, 3.1)
TARGETS = {"weekday": 0.21, "weekend": 0.32, "65+": 0.324}
# Slots a visit can fill: (index in the day, name, open to people with work or school)
SLOTS = {"weekday": [(1, "09-13", False), (2, "13-17", False), (4, "18-21", True)],
         "weekend": [(0, "08-12", True), (1, "12-16", True), (2, "16-18", True), (3, "18-21", True)]}
# Chance per slot of being at a pub or cinema meeting with friends (social_encounters), for people aged 10 and over who are
# not in a visit then: (no work or school, work or school). Measured in /nobackup/klcn31/covid_fit_check/visits/friend_rates
MEETINGS = {"weekday": [(0.047, 0.0), (0.047, 0.0), (0.0625, 0.074)], "weekend": [(0.0625, 0.0715)] * 4}
GROUPS = [("10-14", 10, 15), ("15-24", 15, 25), ("25-44", 25, 45), ("45-64", 45, 65), ("65+", 65, 256), ("under 10", 0, 10)]


class World:
    def __init__(self, path, household_type=9):
        a = {n: np.load(Path(path) / f"{n}.npy") for n in
             ("age", "home", "home_type", "has_primary", "work_mode", "friends_start", "friends")}
        self.age, self.has_primary, self.work_mode = a["age"], a["has_primary"], a["work_mode"]
        self.friends_start, self.friends = a["friends_start"], a["friends"]
        self.n = len(self.age)
        self.home = np.where(a["home_type"] == household_type, a["home"], -1)
        self.venues = int(a["home"].max()) + 1
        # The follow rule: an under-10's parent is the lowest-id adult of the household
        adults = np.flatnonzero((self.age >= 18) & (self.home >= 0))[::-1]
        first = np.full(self.venues, -1, np.int32)
        first[self.home[adults]] = adults
        self.kids = np.flatnonzero((self.age < 10) & (self.home >= 0))
        self.parent = first[self.home[self.kids]]
        self.kids, self.parent = self.kids[self.parent >= 0], self.parent[self.parent >= 0]


def draw_meetings(world, day, rng):
    """For each of SLOTS[day], whether each person is at a pub or cinema meeting, if not in a visit."""
    return [(world.age >= 10) & (rng.random(world.n, np.float32) < np.where(world.has_primary, primary, none))
            for none, primary in MEETINGS[day]]


def propose(world, day, host_rates, meetings, rng):
    """(hosts, guests, slots) of one day's accepted invitations, by the rules of JUNE2's encounter manager."""
    rate = np.where(world.has_primary, host_rates["primary"], host_rates["none"]).astype(np.float32)
    degree = np.diff(world.friends_start)
    hosts = np.flatnonzero((rng.random(world.n, np.float32) < rate) & (world.age >= 10) & (world.home >= 0) & (degree > 0))
    slots = np.array([s[0] for s in SLOTS[day]])
    open_to_all = np.array([s[2] for s in SLOTS[day]])
    pick = np.where(world.has_primary[hosts], open_to_all.nonzero()[0][rng.integers(0, open_to_all.sum(), len(hosts))],
                    rng.integers(0, len(slots), len(hosts)))
    hosting = np.full(world.n, -1, np.int8)
    hosting[hosts] = pick
    # Each host invites a random subset of their friends
    invited = np.clip(rng.poisson(INVITE_MEAN, len(hosts)), 1, degree[hosts])
    d = degree[hosts]
    owner = np.repeat(np.arange(len(hosts)), d)
    first = np.cumsum(d) - d
    edge = np.arange(len(owner)) - first[owner]
    order = np.lexsort((rng.random(len(owner)), owner))
    keep = order[edge < invited[owner]]
    owner = owner[keep]
    guest = world.friends[world.friends_start[hosts[owner]] + edge[keep]]
    slot = pick[owner]
    # Busy or unsuitable guests refuse; someone invited twice for one slot takes one at random
    ok = (world.age[guest] >= 10) & (open_to_all[slot] | ~world.has_primary[guest]) & (hosting[guest] != slot)
    for k, at_meeting in enumerate(meetings):
        ok &= (slot != k) | ~at_meeting[guest]
    proposed = len(ok)
    owner, guest, slot = owner[ok], guest[ok], slot[ok]
    shuffle = rng.permutation(len(guest))
    _, one = np.unique(guest[shuffle].astype(np.int64) * len(slots) + slot[shuffle], return_index=True)
    one = shuffle[one]
    print(f"    {day}: {len(hosts)} hosts, {proposed} invitations, {len(one) / max(proposed, 1):.3f} accepted")
    return hosts[owner[one]], guest[one], slot[one]


def in_visits(world, day, hosts, guests, slots, meetings, rng):
    """Whether each person is in a visit at any time of the day. `slots` index SLOTS[day], as `meetings` does."""
    anyone = np.zeros(world.n, bool)
    for k in range(len(SLOTS[day])):
        h, g = hosts[slots == k], guests[slots == k]
        working_hours = day == "weekday" and not SLOTS[day][k][2]
        if day == "weekend":
            out = np.full(world.n, 0.5, np.float32)
        elif working_hours:
            at_work = np.select([world.work_mode == HYBRID, world.work_mode == FROM_HOME], [0.6, 0.0], 1.0)
            out = np.where(world.has_primary, at_work, 0.4).astype(np.float32)
        else:
            out = np.where(world.has_primary, 0.3, 0.4).astype(np.float32)
        at_home = rng.random(world.n, np.float32) >= out
        at_home[meetings[k]] = False
        at_home[h], at_home[g] = True, False
        visited = np.zeros(world.venues, bool)
        visited[world.home[h]] = True
        here = at_home & (world.home >= 0) & visited[world.home]
        here[g] = True
        # Under-10s are wherever their parent is, except when the child is at school or the parent is at work
        stays = np.zeros(len(world.kids), bool)
        if working_hours:
            stays = world.has_primary[world.kids] | (world.has_primary[world.parent] & ~at_home[world.parent])
        follow = ~stays
        here[world.kids[follow]] = here[world.parent[follow]]
        anyone |= here
    return anyone


def shares(world, person):
    out = {name: person[(world.age >= lo) & (world.age < hi)].mean() for name, lo, hi in GROUPS}
    out["15+"] = person[world.age >= 15].mean()
    return out


def report(by_day):
    average = {g: (5 * by_day["weekday"][g] + 2 * by_day["weekend"][g]) / 7 for g in by_day["weekday"]}
    print(f"  {'share in a visit':18}{'weekday':>9}{'weekend':>9}{'average':>9}")
    for g in average:
        print(f"  {g:18}{by_day['weekday'][g]:>9.4f}{by_day['weekend'][g]:>9.4f}{average[g]:>9.4f}")
    return average


def estimate(world, share):
    rates = {d: {"none": 0.05 * share, "primary": 0.04 * share} for d in SLOTS}
    for i in range(8):
        print(f"round {i}: " + ", ".join(f"{d} {k} {v:.4f}" for d in rates for k, v in rates[d].items()))

        def one(day):
            rng = np.random.default_rng([i, day == "weekend"])
            meetings = draw_meetings(world, day, rng)
            h, g, s = propose(world, day, rates[day], meetings, rng)
            return shares(world, in_visits(world, day, h, g, s, meetings, rng))

        with ThreadPoolExecutor(2) as pool:
            by_day = dict(zip(SLOTS, pool.map(one, SLOTS)))
        average = report(by_day)
        errors = [by_day[d]["15+"] / (share * TARGETS[d]) - 1 for d in SLOTS] + [average["65+"] / (share * TARGETS["65+"]) - 1]
        print("  off target by " + ", ".join(f"{100 * e:+.1f}%" for e in errors))
        if max(map(abs, errors)) < 0.005:
            return
        # Scale each day to its target, and tilt towards people with no work or school to meet the over-65s'
        tilt = (1 + errors[2]) / ((5 * (1 + errors[0]) + 2 * (1 + errors[1])) / 7)
        for d, e in zip(SLOTS, errors):
            rates[d]["none"] /= (1 + e) * tilt
            rates[d]["primary"] /= (1 + e) / tilt


def measure(world, run):
    import h5py
    import yaml
    start = yaml.safe_load((run / "configs/simulation.yaml").read_text())["time"]["start_date"]
    start = datetime.date.fromisoformat(str(start))
    cycle = yaml.safe_load((run / "configs/schedules.yaml").read_text())["day_type_cycle"]
    with h5py.File(run / "simulation_events.h5") as f:
        kinds = [k.decode() for k in f["metadata/registries/encounter_types"][:]]
        rows = f["events/coordinated_encounters"][:]
    # The other kinds are meetings at pubs and cinemas
    visits = [i for i, k in enumerate(kinds) if k.endswith("_visits")]
    print("counting", [kinds[i] for i in visits], "out of", kinds)
    is_visit = np.isin(rows["encounter_type_id"], visits)
    by_day = {d: [] for d in SLOTS}
    day_number = np.floor(rows["time"] + 1e-6).astype(int)
    for day in np.unique(day_number):
        # JUNE2 starts the cycle on the run's first day, whatever its date
        kind = cycle[day % len(cycle)]
        today = rows[(day_number == day) & is_visit]
        others = rows[(day_number == day) & ~is_visit]
        meetings = []
        for s in SLOTS[kind]:
            here = others[others["slot"] == s[0]]
            meetings.append(np.zeros(world.n, bool))
            meetings[-1][here["person_a"]] = meetings[-1][here["person_b"]] = True
        index = {s[0]: k for k, s in enumerate(SLOTS[kind])}
        slots = np.array([index.get(s, -1) for s in range(8)])[today["slot"]]
        rng = np.random.default_rng(day)
        result = shares(world, in_visits(world, kind, today["person_a"], today["person_b"], slots, meetings, rng))
        by_day[kind].append(result)
        print(f"  {start + datetime.timedelta(int(day))} {kind}: {len(today)} guests, "
              f"{len(np.unique(today['group_id']))} visits, {result['15+']:.4f} of people 15+")
    report({d: {g: np.mean([r[g] for r in rs]) for g in rs[0]} for d, rs in by_day.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["estimate", "measure"])
    parser.add_argument("world", type=Path)
    parser.add_argument("run", type=Path, nargs="?")
    parser.add_argument("--target-share", type=float, default=0.5)
    args = parser.parse_args()
    world = World(args.world)
    estimate(world, args.target_share) if args.mode == "estimate" else measure(world, args.run)
