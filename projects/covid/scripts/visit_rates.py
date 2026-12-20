"""Share of people in Household visits per day: estimated before a run, or measured from a run's encounter log.

    python visit_rates.py estimate WORLD_DIR --relatives DIR [--family-share 0.5]
    python visit_rates.py estimate WORLD_DIR --target-share 0.5
    python visit_rates.py measure WORLD_DIR RUN_DIR

WORLD_DIR holds the arrays written by extract_visit_world.py, and DIR the network written by build_relatives.py. Rates
are over people aged 15 and over, as in the UK Time Use Survey. A person is in a visit if they host it, are a guest, or are at home while it happens there. The encounter
log holds only hosts and guests, so who else is at home is drawn here from the participation rates in
templates_second/schedules.yaml, in both modes. People meeting friends at a pub or cinema are neither at home nor free to
visit: `measure` reads them from the log, `estimate` draws them at the rates in MEETINGS. Illness and Policies are
ignored, so measure only days before the Policies start.

`estimate` finds the hosting rates (participation of household_visit for Friend visits and family_visit for Family visits)
at which the shares meet the targets, times --target-share, with --family-share of the people in visits in Family visits.
Without --relatives it does Friend visits alone.

The family share is people in Family visits over the sum of people in each kind, so someone in both counts in both."""
import argparse
import datetime
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HYBRID, FROM_HOME = 2, 3  # WORK_MODES in extract_visit_world.py
INVITE_MEAN = 1.84
KINDS = ("family", "friend")  # in the order of their priority in coordinated_encounters.yaml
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
    def __init__(self, path, relatives=None, household_type=9):
        a = {n: np.load(Path(path) / f"{n}.npy") for n in
             ("age", "home", "home_type", "has_primary", "work_mode", "friends_start", "friends")}
        self.age, self.has_primary, self.work_mode = a["age"], a["has_primary"], a["work_mode"]
        self.networks = {"friend": (a["friends_start"], a["friends"])}
        if relatives:
            self.networks["family"] = tuple(np.load(Path(relatives) / f"{n}.npy") for n in ("relatives_start", "relatives"))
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
    """{kind: (hosts, guests, slots)} of one day's accepted invitations, by the rules of JUNE2's encounter manager.
    `host_rates` is {kind: {"none": rate, "primary": rate}}."""
    open_to_all = np.array([s[2] for s in SLOTS[day]])
    n_slots = len(open_to_all)
    hosting = np.zeros((n_slots, world.n), bool)  # slots a person has committed as a host
    owners, guests, slots, kinds = [], [], [], []
    for number, kind in enumerate(KINDS):
        if kind not in host_rates:
            continue
        start, partners = world.networks[kind]
        rate = np.where(world.has_primary, host_rates[kind]["primary"], host_rates[kind]["none"]).astype(np.float32)
        hosts = np.flatnonzero((rng.random(world.n, np.float32) < rate) & (world.age >= 10) & (world.home >= 0) &
                               (np.diff(start) > 0))
        # A random slot the host is free in
        order = rng.random((n_slots, len(hosts)))
        order[~open_to_all[:, None] & world.has_primary[hosts]] = 2
        order[hosting[:, hosts]] = 2
        pick = order.argmin(axis=0)
        free = order.min(axis=0) < 2
        hosts, pick = hosts[free], pick[free]
        hosting[pick, hosts] = True
        # Each host invites a random subset of their network
        degree = start[hosts + 1] - start[hosts]
        invited = np.clip(rng.poisson(INVITE_MEAN, len(hosts)), 1, degree)
        owner = np.repeat(np.arange(len(hosts)), degree)
        edge = np.arange(len(owner)) - (np.cumsum(degree) - degree)[owner]
        shuffled = np.lexsort((rng.random(len(owner)), owner))
        keep = shuffled[edge < invited[owner]]
        owner = owner[keep]
        owners.append(hosts[owner])
        guests.append(partners[start[hosts[owner]] + edge[keep]])
        slots.append(pick[owner])
        kinds.append(np.full(len(owner), number))
    owner, guest, slot, kind = map(np.concatenate, (owners, guests, slots, kinds))
    # Busy or unsuitable guests refuse; someone invited twice for one slot takes one at random
    ok = (world.age[guest] >= 10) & (open_to_all[slot] | ~world.has_primary[guest]) & ~hosting[slot, guest]
    for k, at_meeting in enumerate(meetings):
        ok &= (slot != k) | ~at_meeting[guest]
    rows = rng.permutation(np.flatnonzero(ok))
    _, one = np.unique(guest[rows].astype(np.int64) * n_slots + slot[rows], return_index=True)
    rows = rows[one]
    accepted = {}
    for number, name in enumerate(KINDS):
        if name in host_rates:
            mine = rows[kind[rows] == number]
            accepted[name] = owner[mine], guest[mine], slot[mine]
            print(f"    {day} {name}: {len(mine)} guests, {len(mine) / max((kind == number).sum(), 1):.3f} of invitations")
    return accepted


def in_visits(world, day, visits, meetings, rng):
    """{kind: whether each person is in such a visit at any time of the day}, and the same for "any". `visits` is
    {kind: (hosts, guests, slots)}, whose slots index SLOTS[day], as `meetings` does."""
    people = {kind: np.zeros(world.n, bool) for kind in visits}
    for k in range(len(SLOTS[day])):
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
        for hosts, guests, slots in visits.values():
            at_home[hosts[slots == k]] = True
        for hosts, guests, slots in visits.values():
            at_home[guests[slots == k]] = False
        # Under-10s are wherever their parent is, except when the child is at school or the parent is at work
        stays = np.zeros(len(world.kids), bool)
        if working_hours:
            stays = world.has_primary[world.kids] | (world.has_primary[world.parent] & ~at_home[world.parent])
        for kind, (hosts, guests, slots) in visits.items():
            visited = np.zeros(world.venues, bool)
            visited[world.home[hosts[slots == k]]] = True
            here = at_home & (world.home >= 0) & visited[world.home]
            here[guests[slots == k]] = True
            here[world.kids[~stays]] = here[world.parent[~stays]]
            people[kind] |= here
    people["any"] = np.logical_or.reduce(list(people.values()))
    return people


def shares(world, people):
    """{group: share in any visit}, plus the share of people aged 15 and over in each kind."""
    out = {name: people["any"][(world.age >= lo) & (world.age < hi)].mean() for name, lo, hi in GROUPS}
    out["15+"] = people["any"][world.age >= 15].mean()
    for kind in people:
        if kind != "any":
            out[f"15+ {kind}"] = people[kind][world.age >= 15].mean()
            out[f"65+ {kind}"] = people[kind][world.age >= 65].mean()
    return out


def report(by_day):
    average = {g: (5 * by_day["weekday"][g] + 2 * by_day["weekend"][g]) / 7 for g in by_day["weekday"]}
    print(f"  {'share in a visit':18}{'weekday':>9}{'weekend':>9}{'average':>9}")
    for g in average:
        print(f"  {g:18}{by_day['weekday'][g]:>9.4f}{by_day['weekend'][g]:>9.4f}{average[g]:>9.4f}")
    return average


def estimate(world, share, family_share):
    split = {"friend": 1.0}
    if "family" in world.networks:
        split = {"family": family_share, "friend": 1 - family_share}
    rates = {d: {kind: {"none": 0.05 * share * part, "primary": 0.04 * share * part} for kind, part in split.items()}
             for d in SLOTS}
    for i in range(12):
        print(f"round {i}: " + ", ".join(f"{d} {kind} {who} {v:.4f}" for d in rates for kind in rates[d]
                                         for who, v in rates[d][kind].items()))

        def one(day):
            rng = np.random.default_rng([i, day == "weekend"])
            meetings = draw_meetings(world, day, rng)
            visits = propose(world, day, rates[day], meetings, rng)
            return shares(world, in_visits(world, day, visits, meetings, rng))

        with ThreadPoolExecutor(2) as pool:
            by_day = dict(zip(SLOTS, pool.map(one, SLOTS)))
        average = report(by_day)
        errors = [by_day[d]["15+"] / (share * TARGETS[d]) - 1 for d in SLOTS] + [average["65+"] / (share * TARGETS["65+"]) - 1]
        # How far each kind's part of the visits is from the wanted split, on each day
        part_errors = {d: {kind: by_day[d][f"15+ {kind}"] / sum(by_day[d][f"15+ {k}"] for k in split) / part - 1
                           for kind, part in split.items()} for d in SLOTS}
        worst_part = max(abs(e) for d in SLOTS for e in part_errors[d].values())
        print("  off target by " + ", ".join(f"{100 * e:+.1f}%" for e in errors) + f"; split by {100 * worst_part:.1f}%",
              flush=True)
        if max(*map(abs, errors), worst_part) < 0.005:
            return
        # Scale each day to its target, and tilt towards people with no work or school to meet the over-65s'
        tilt = (1 + errors[2]) / ((5 * (1 + errors[0]) + 2 * (1 + errors[1])) / 7)
        for d, e in zip(SLOTS, errors):
            for kind in split:
                scale = (1 + e) * (1 + part_errors[d][kind])
                rates[d][kind]["none"] /= scale * tilt
                rates[d][kind]["primary"] /= scale / tilt
    print("did not settle")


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
    visits = {k: kinds.index(f"{k}_visits") for k in KINDS if f"{k}_visits" in kinds}
    print("counting", [kinds[i] for i in visits.values()], "out of", kinds)
    is_visit = np.isin(rows["encounter_type_id"], list(visits.values()))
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
        by_kind = {}
        for name, number in visits.items():
            mine = today["encounter_type_id"] == number
            by_kind[name] = today["person_a"][mine], today["person_b"][mine], slots[mine]
        result = shares(world, in_visits(world, kind, by_kind, meetings, rng))
        by_day[kind].append(result)
        print(f"  {start + datetime.timedelta(int(day))} {kind}: {len(today)} guests, "
              f"{len(np.unique(today['group_id']))} visits, {result['15+']:.4f} of people 15+")
    report({d: {g: np.mean([r[g] for r in rs]) for g in rs[0]} for d, rs in by_day.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["estimate", "measure"])
    parser.add_argument("world", type=Path)
    parser.add_argument("run", type=Path, nargs="?")
    parser.add_argument("--relatives", type=Path)
    parser.add_argument("--target-share", type=float, default=1.0)
    parser.add_argument("--family-share", type=float, default=0.5)
    args = parser.parse_args()
    world = World(args.world, args.relatives)
    estimate(world, args.target_share, args.family_share) if args.mode == "estimate" else measure(world, args.run)
