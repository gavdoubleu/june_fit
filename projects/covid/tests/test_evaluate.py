"""COVID Evaluator and its builders, on small synthetic worlds, runs and Targets.

Run (needs h5py, numpy, pyyaml):
    uv run --no-project --with h5py,pyyaml,pytest --with-editable . pytest projects/covid/tests
"""
import csv
import datetime
import json
import sys
from pathlib import Path

import h5py
import numpy as np
import pytest
import yaml

PROJECT_DIRECTORY = Path(__file__).parents[1]
sys.path.insert(0, str(PROJECT_DIRECTORY))
sys.path.insert(0, str(PROJECT_DIRECTORY / "data"))
import build_region_lookup  # noqa: E402
import build_targets  # noqa: E402
import evaluate  # noqa: E402

REGIONS = evaluate.REGIONS
WINDOW_START, WINDOW_END = datetime.date(2020, 3, 1), datetime.date(2020, 6, 30)
WINDOW_DAYS = (WINDOW_END - WINDOW_START).days + 1
RUN_START, RUN_END = datetime.date(2020, 2, 1), datetime.date(2020, 7, 31)
PEOPLE_PER_REGION = 1000
# The table of #77 (https://github.com/gavdoubleu/june_fit/issues/77), to 4 dp.
ISSUE_77_SHARES = {
    "South East": 0.1194, "London": 0.1163, "North West": 0.1064, "East of England": 0.0973,
    "West Midlands": 0.0938, "South West": 0.0914, "Yorkshire and The Humber": 0.0892, "Scotland": 0.0888,
    "East Midlands": 0.0829, "Wales": 0.0607, "North East": 0.0538,
}


# Fixtures.


def write_world(path, created="2026-12-04T10:21:11.977059", seed=0):
    """A world shaped like gb_2020: one level-1 unit under each of 11 level-0 units, the level-0 units last
    (ids 11–21), PEOPLE_PER_REGION people at each level-1 unit, `population/ids` a shuffled permutation."""
    count = len(REGIONS)
    ids = np.arange(2 * count, dtype=np.int32)
    levels = np.array([1] * count + [0] * count, dtype=np.uint8)
    parents = np.array(list(range(count, 2 * count)) + [-1] * count, dtype=np.int32)
    names = [f"L{unit}" for unit in range(count)] + list(REGIONS)
    people = count * PEOPLE_PER_REGION
    person_ids = np.random.default_rng(seed).permutation(people).astype(np.int32)
    with h5py.File(path, "w") as world:
        world.attrs.update({"MAY_version": "0.1.0", "creation_timestamp": created,
                            "num_geo_units": np.int64(ids.size), "num_people": np.int64(people)})
        world["geography/ids"] = ids
        world["geography/levels"] = levels
        world["geography/parent_ids"] = parents
        world.create_dataset("metadata/names/geography", data=names, dtype=h5py.string_dtype())
        world["population/ids"] = person_ids
        # Home of the person in each row: level-1 unit person_id // PEOPLE_PER_REGION.
        world["population/geo_unit_ids"] = (person_ids // PEOPLE_PER_REGION).astype(np.int32)
    return path


def people_of(region_code):
    """Person ids whose home is in a Region (see write_world)."""
    return np.arange(region_code * PEOPLE_PER_REGION, (region_code + 1) * PEOPLE_PER_REGION)


def target_counts():
    """Observed deaths, array (Region code, day of window): an epidemic wave a few deaths high."""
    day = np.arange(WINDOW_DAYS)
    wave = 3 * np.exp(-((day - 40) / 20.0) ** 2)
    return np.array([np.round(wave * (1 + code / 10)).astype(int) for code in range(len(REGIONS))])


def write_targets(data_dir, counts):
    with open(data_dir / evaluate.TARGETS_FILE, "w", newline="") as targets_file:
        writer = csv.writer(targets_file)
        writer.writerow(["date", "region", "deaths"])
        for code, region in enumerate(REGIONS):
            for day in range(WINDOW_DAYS):
                writer.writerow([(WINDOW_START + datetime.timedelta(days=day)).isoformat(), region,
                                 counts[code, day]])


def write_run(run_dir, world_path, deaths, start=RUN_START, end=RUN_END):
    """A JUNE2 run dir: manifest, config snapshot and events file with `deaths` [(person id, time)];
    deaths=None writes an /events group with no deaths dataset."""
    (run_dir / "configs").mkdir(parents=True)
    (run_dir / "manifest.yaml").write_text(yaml.safe_dump(
        {"run_id": run_dir.name, "lineage": {"world_path": str(world_path), "resumed_from": None}}))
    (run_dir / "configs" / "simulation.yaml").write_text(
        f'time:\n    start_date : "{start}"\n    end_date : "{end}"\n')
    with h5py.File(run_dir / evaluate.EVENTS_FILE, "w") as events:
        group = events.create_group("events")
        if deaths is not None:
            dtype = np.dtype([("person_id", "<i4"), ("venue_id", "<i4"), ("time", "<f8")])
            rows = np.array([(person, 0, time) for person, time in deaths], dtype=dtype)
            group.create_dataset("deaths", data=rows)
    return run_dir


def deaths_matching(counts, start=RUN_START, shift_days=0, offset=0.5):
    """One death per counted Region-day, at mid-day, each by a distinct person of that Region."""
    deaths = []
    first_window_day = (WINDOW_START - start).days
    for code in range(len(REGIONS)):
        people = iter(people_of(code))
        for day, count in enumerate(counts[code]):
            deaths += [(next(people), first_window_day + day + shift_days + offset) for _ in range(count)]
    return deaths


@pytest.fixture
def setup(tmp_path):
    """(world path, Data dir) with the Region lookup built by the real builder."""
    world_path = write_world(tmp_path / "world.h5")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    build_region_lookup.main([str(world_path), "--out", str(tmp_path / "lookup" / "region-lookup.npz"),
                              "--data-dir", str(data_dir), "--skip-sha256"])
    write_targets(data_dir, target_counts())
    return world_path, data_dir


def score(trial_dir, data_dir, result_path, *flags):
    exit_code = evaluate.main(["--trial-dir", str(trial_dir), "--data", str(data_dir), "--out", str(result_path),
                               *flags])
    return exit_code, json.loads(result_path.read_text())


def score_deaths(tmp_path, setup, deaths, name="trial", **run):
    world_path, data_dir = setup
    write_run(tmp_path / name / "run", world_path, deaths, **run)
    return score(tmp_path / name, data_dir, tmp_path / f"{name}.json")


def assert_failed(exit_code, result, reason):
    assert exit_code == 1
    assert result["status"] == "failed" and result["loss"] is None
    assert reason in result["diagnostics"]["reason"]


# Shares.


def test_shares_reproduce_issue_77_table():
    shares = evaluate.design_effect_shares([population for _, population in evaluate.REGION_POPULATIONS],
                                           rho=0.02, cluster_population=180_000)
    assert {region: round(float(share), 4) for region, share in zip(REGIONS, shares)} == ISSUE_77_SHARES


def test_share_limits():
    populations = [population for _, population in evaluate.REGION_POPULATIONS]
    assert evaluate.design_effect_shares(populations, 1.0, 180_000) == pytest.approx(np.full(11, 1 / 11))
    assert evaluate.design_effect_shares(populations, 0.0, 180_000) == pytest.approx(
        np.array(populations) / sum(populations))


# Scoring.


def test_matching_model_scores_lowest(tmp_path, setup):
    counts = target_counts()
    exit_code, matching = score_deaths(tmp_path, setup, deaths_matching(counts), "matching")
    assert exit_code == 0 and matching["status"] == "ok"
    for name, deaths in {
        "late": deaths_matching(counts, shift_days=5),
        "early": deaths_matching(counts, shift_days=-5),
        "half": deaths_matching(counts // 2),
        "double": deaths_matching(2 * counts),
    }.items():
        _, other = score_deaths(tmp_path, setup, deaths, name)
        assert other["status"] == "ok"
        assert matching["loss"] < other["loss"], name
    regions = matching["diagnostics"]["regions"]
    assert set(matching["terms"]) == set(REGIONS)
    for code, region in enumerate(REGIONS):
        assert regions[region]["observed"] == regions[region]["modelled"] == counts[code].sum()


def test_deaths_outside_window_are_not_scored(tmp_path, setup):
    counts = target_counts()
    inside = deaths_matching(counts)
    _, baseline = score_deaths(tmp_path, setup, inside, "inside")
    february = (WINDOW_START - RUN_START).days - 0.01  # 29 Feb, just before the window
    july = (WINDOW_END - RUN_START).days + 1.0  # 1 Jul, just after it
    spare = people_of(0)[-10:]
    extra = [(spare[0], 0.0), (spare[1], february), (spare[2], july), (spare[3], july + 25)]
    _, with_outside = score_deaths(tmp_path, setup, inside + extra, "outside")
    assert with_outside["loss"] == pytest.approx(baseline["loss"], rel=1e-12)
    assert with_outside["diagnostics"]["model_deaths_before_window"] == 2
    assert with_outside["diagnostics"]["model_deaths_after_window"] == 2


def test_death_falls_on_start_plus_floor_of_time(tmp_path, setup):
    """A death at t = 29.99 from 1 Feb is on 1 Mar (day 0 of the window); at 28.99 it is on 29 Feb."""
    person = people_of(0)[0]
    _, on_first_day = score_deaths(tmp_path, setup, [(person, 29.99)], "first")
    _, before = score_deaths(tmp_path, setup, [(person, 28.99)], "before")
    assert on_first_day["diagnostics"]["regions"][REGIONS[0]]["modelled"] == 1
    assert before["diagnostics"]["model_deaths_before_window"] == 1


def test_region_with_no_model_deaths_is_scored(tmp_path, setup):
    counts = target_counts()
    without_wales = counts.copy()
    without_wales[REGIONS.index("Wales")] = 0
    exit_code, result = score_deaths(tmp_path, setup, deaths_matching(without_wales))
    assert exit_code == 0 and result["status"] == "ok"
    assert np.isfinite(result["loss"])
    assert result["diagnostics"]["regions"]["Wales"]["modelled"] == 0
    assert result["terms"]["Wales"] > result["terms"]["London"]


def test_run_with_no_deaths_dataset_is_scored(tmp_path, setup):
    exit_code, result = score_deaths(tmp_path, setup, None)
    assert exit_code == 0 and result["status"] == "ok"
    assert result["diagnostics"]["model_deaths"] == 0


def test_run_starting_after_window_start_is_scored(tmp_path, setup):
    counts = target_counts()
    late_start = datetime.date(2020, 3, 10)
    counts[:, : (late_start - WINDOW_START).days] = 0
    exit_code, result = score_deaths(tmp_path, setup, deaths_matching(counts, start=late_start), start=late_start)
    assert exit_code == 0 and result["status"] == "ok"
    assert result["diagnostics"]["model_deaths_before_window"] == 0
    assert result["diagnostics"]["regions"]["London"]["modelled"] == counts[0].sum()


def test_run_ending_before_window_end_fails(tmp_path, setup):
    exit_code, result = score_deaths(tmp_path, setup, [], end=datetime.date(2020, 6, 29))
    assert_failed(exit_code, result, "before the Scoring window ends")


def test_run_ending_on_window_end_is_scored(tmp_path, setup):
    exit_code, _ = score_deaths(tmp_path, setup, deaths_matching(target_counts()), end=WINDOW_END)
    assert exit_code == 0


# The world guard.


def test_run_of_a_different_world_is_refused(tmp_path, setup):
    other = write_world(tmp_path / "other.h5", created="2027-01-01T00:00:00")
    _, data_dir = setup
    write_run(tmp_path / "trial" / "run", other, deaths_matching(target_counts()))
    exit_code, result = score(tmp_path / "trial", data_dir, tmp_path / "result.json")
    assert_failed(exit_code, result, "is not the Region lookup's")


def test_world_copied_elsewhere_is_accepted(tmp_path, setup):
    world_path, data_dir = setup
    copy = tmp_path / "moved" / "world.h5"
    copy.parent.mkdir()
    copy.write_bytes(world_path.read_bytes())
    write_run(tmp_path / "trial" / "run", copy, deaths_matching(target_counts()))
    exit_code, _ = score(tmp_path / "trial", data_dir, tmp_path / "result.json")
    assert exit_code == 0


def test_missing_world_is_refused(tmp_path, setup):
    _, data_dir = setup
    write_run(tmp_path / "trial" / "run", tmp_path / "gone.h5", [])
    exit_code, result = score(tmp_path / "trial", data_dir, tmp_path / "result.json")
    assert_failed(exit_code, result, "is missing")


def test_missing_manifest_is_refused(tmp_path, setup):
    world_path, data_dir = setup
    run_dir = write_run(tmp_path / "trial" / "run", world_path, [])
    (run_dir / "manifest.yaml").unlink()
    exit_code, result = score(tmp_path / "trial", data_dir, tmp_path / "result.json")
    assert_failed(exit_code, result, "run manifest not found")


def test_relative_world_path_is_refused(tmp_path, setup):
    world_path, data_dir = setup
    write_run(tmp_path / "trial" / "run", Path("world.h5"), [])
    exit_code, result = score(tmp_path / "trial", data_dir, tmp_path / "result.json")
    assert_failed(exit_code, result, "is relative")


# Missing or malformed output.


def test_missing_events_file_fails(tmp_path, setup):
    world_path, data_dir = setup
    run_dir = write_run(tmp_path / "trial" / "run", world_path, [])
    (run_dir / evaluate.EVENTS_FILE).unlink()
    assert_failed(*score(tmp_path / "trial", data_dir, tmp_path / "result.json"), "run output not found")


def test_unreadable_events_file_fails(tmp_path, setup):
    world_path, data_dir = setup
    run_dir = write_run(tmp_path / "trial" / "run", world_path, [])
    (run_dir / evaluate.EVENTS_FILE).write_text("not HDF5")
    assert_failed(*score(tmp_path / "trial", data_dir, tmp_path / "result.json"), "not a readable HDF5 file")


def test_events_file_without_events_group_fails(tmp_path, setup):
    world_path, data_dir = setup
    run_dir = write_run(tmp_path / "trial" / "run", world_path, [])
    with h5py.File(run_dir / evaluate.EVENTS_FILE, "w") as events:
        events.create_group("lookups")
    assert_failed(*score(tmp_path / "trial", data_dir, tmp_path / "result.json"), "no /events group")


def test_deaths_without_time_field_fail(tmp_path, setup):
    world_path, data_dir = setup
    run_dir = write_run(tmp_path / "trial" / "run", world_path, None)
    with h5py.File(run_dir / evaluate.EVENTS_FILE, "a") as events:
        events["events"].create_dataset("deaths", data=np.zeros(3, dtype=[("person_id", "<i4")]))
    assert_failed(*score(tmp_path / "trial", data_dir, tmp_path / "result.json"), "/events/deaths")


def test_missing_run_config_fails(tmp_path, setup):
    world_path, data_dir = setup
    run_dir = write_run(tmp_path / "trial" / "run", world_path, [])
    (run_dir / "configs" / "simulation.yaml").unlink()
    assert_failed(*score(tmp_path / "trial", data_dir, tmp_path / "result.json"), "run config not found")


@pytest.mark.parametrize("deaths, reason", [
    ([(0, float("nan"))], "finite"),
    ([(0, -1.0)], "not negative"),
    ([(0, 40.0), (0, 41.0)], "more than once"),
    ([(len(REGIONS) * PEOPLE_PER_REGION, 40.0)], "outside the Region lookup"),
    ([(-1, 40.0)], "outside the Region lookup"),
])
def test_malformed_deaths_fail(tmp_path, setup, deaths, reason):
    assert_failed(*score_deaths(tmp_path, setup, deaths), reason)


def test_person_without_region_fails(tmp_path, setup):
    world_path, data_dir = setup
    lookup_path = (data_dir / evaluate.REGION_LOOKUP_FILE).resolve()
    with np.load(lookup_path) as lookup:
        arrays = dict(lookup)
    arrays["region"][5] = -1
    np.savez_compressed(lookup_path, **arrays)
    assert_failed(*score_deaths(tmp_path, setup, [(5, 40.0)]), "have no Region")


def test_missing_lookup_fails_naming_the_builder(tmp_path, setup):
    world_path, data_dir = setup
    (data_dir / evaluate.REGION_LOOKUP_FILE).unlink()
    assert_failed(*score_deaths(tmp_path, setup, []), "build_region_lookup.py")


# The Region lookup builder.


def test_lookup_scatters_by_person_id_not_row(tmp_path, setup):
    world_path, data_dir = setup
    with np.load(data_dir / evaluate.REGION_LOOKUP_FILE) as lookup:
        region = lookup["region"]
        assert region.dtype == np.int8
        assert str(lookup["num_people"]) == str(len(REGIONS) * PEOPLE_PER_REGION)
        assert str(lookup["world_path"]) == str(world_path.resolve())
    assert np.array_equal(region, np.repeat(np.arange(len(REGIONS)), PEOPLE_PER_REGION))
    assert (data_dir / evaluate.REGION_LOOKUP_FILE).is_symlink()


def test_region_codes_name_the_level_0_units(setup):
    _, data_dir = setup
    with open(data_dir / evaluate.REGION_CODES_FILE) as codes_file:
        rows = list(csv.DictReader(codes_file))
    assert [(int(row["code"]), row["region"], int(row["geo_unit_id"])) for row in rows] == [
        (code, region, len(REGIONS) + code) for code, region in enumerate(REGIONS)]


def test_committed_region_codes_match_the_evaluator():
    evaluate.read_region_codes(PROJECT_DIRECTORY / "data")


def test_lookup_records_world_sha256(tmp_path):
    world_path = write_world(tmp_path / "world.h5")
    out = tmp_path / "region-lookup.npz"
    build_region_lookup.main([str(world_path), "--out", str(out), "--data-dir", str(tmp_path)])
    with np.load(out) as lookup:
        assert str(lookup["world_sha256"]) == build_region_lookup.sha256_of(world_path)


# The Targets builder.


def source_row(region, date, deaths, source_id=build_targets.SOURCE_ID):
    return {"xlgu": region, "period_start": date.isoformat(), "period_end": date.isoformat(),
            "deaths": str(deaths), "source_id": source_id}


def source_rows(first_day=None):
    """Every Region daily from its first day (default: 1 Feb) to 31 Jul, deaths = day of the month."""
    first_day = first_day or {}
    rows = []
    for region in REGIONS:
        date = first_day.get(region, datetime.date(2020, 2, 1))
        while date <= datetime.date(2020, 7, 31):
            rows.append(source_row(region, date, date.day))
            date += datetime.timedelta(days=1)
    return rows


def test_targets_keep_the_window_and_zero_fill_leading_days():
    north_east_first = datetime.date(2020, 3, 15)
    rows = source_rows({"North East": north_east_first})
    rows.append(source_row("London", datetime.date(2020, 4, 1), 999, source_id="ons_weekly"))
    targets = build_targets.daily_deaths(rows)
    assert all(len(series) == WINDOW_DAYS for series in targets.values())
    leading = (north_east_first - WINDOW_START).days
    assert targets["North East"][:leading] == [0] * leading
    assert targets["North East"][leading] == 15
    assert targets["London"][0] == 1 and targets["London"][-1] == 30


def test_targets_refuse_a_gap_after_the_first_row():
    rows = [row for row in source_rows() if not (row["xlgu"] == "Wales" and row["period_start"] == "2020-04-10")]
    with pytest.raises(ValueError, match="Wales: 1 days missing"):
        build_targets.daily_deaths(rows)


def test_targets_refuse_a_missing_region():
    rows = [row for row in source_rows() if row["xlgu"] != "Scotland"]
    with pytest.raises(ValueError, match="not the 11"):
        build_targets.daily_deaths(rows)


def test_targets_builder_regions_match_the_evaluator():
    assert build_targets.REGIONS == REGIONS


def test_committed_targets_cover_the_window():
    observed = evaluate.read_targets(PROJECT_DIRECTORY / "data", WINDOW_START, WINDOW_END)
    assert observed.shape == (len(REGIONS), WINDOW_DAYS)
    assert np.all(observed.sum(axis=1) > 0)
