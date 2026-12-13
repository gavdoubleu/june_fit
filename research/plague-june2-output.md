# Plague JUNE2 output: what the Evaluator can read

Resolves #39 (map #38). Sources: local `JUNE2` on branch `slim-events-output` (HEAD `4589299`), `Black_Death/Analyse_events` (prior fitter), world file `MAY2/MAY/output/Medieval/world_state_medieval_with_fairs_southwest.h5`. Read only. One config-parse probe of `build/disease_sim`, which stopped at load. No simulation was run.

## TL;DR

- **The plague fitting configs do not run on this branch.** Both `config_plague_fitting*/simulation.yaml` have old `output:` keys (`track_by_age_group`, `track_by_venue_type`, `track_by_geography`, `age_groups`), and `disease_sim` stops at load with `unknown field 'track_by_age_group' in 'output'` (checked). `config_plague_fitting/schedules.yaml:22` points to `configs/config_plague/schedules.csv`, which was deleted in `410736f` (a copy is in the untracked `configs/config_plague.tar.xz`). The `config_plague_fitting*` directories are untracked in JUNE2.
- **The slim output covers (a), (b) and (c). No full events h5 and no JUNE2 source change are needed.** Only the config `output:` block has to change (§4):
  - (a) Per-settlement death dates: `events/deaths.time` joined on `person_id` to `lookups/people.geo_unit_id`, which is the home settlement.
  - (b) Ever infected: `len(unique(events/infections.person_id))`.
  - (c) Population: read once from the world file (`population/geo_unit_ids`, 688,436 people). `lookups/population_summary` in each run is an optional alternative.
- **Settlement key:** `geo_unit_id` is shared between the events h5 and the world file. In the world file, `geography/ids == arange(4078)`, and level 2 (`MBD_Temp_ID`, 4072 units) holds every person's home. The name `TEMPnnnnnn` (`metadata/names/geography`) is the same as `MBD_Temp_ID` in the priest CSV. Court rolls have only `MDR_ID` and lat/lon, so they still need a nearest-manor match. That is data preparation, not an engine change.
- **Cost:** the South-West world worst case is under ~60 MB per run and takes a few seconds to read. The old 1.3 GB whole-England sample is no guide: it has 24-row chunks, while the current writer and merger use 100k-row chunks.

## 1. What the plague configs write today

| Item | Finding | Source |
|---|---|---|
| Output block parsed | Only `simulation.yaml` `output:`. The `output.yaml` in each config dir is never loaded (there is no `config_paths` entry for it). | `config_loader.cpp:640-671` |
| Allowed `output:` keys | `stats_interval_days, recorded_event_types, save_full_person_details_for, save_person_activities_for, save_venue_lookup, keep_rank_event_files, compression_level, flush_interval_days, max_event_buffer_size, save_population_summary, save_coordinated_encounters, summary_properties`. Any other key is fatal. | `config_loader.cpp:229-275` |
| Renamed keys | `save_full_person_details` and the value `infected_only` both stop the run and name the new key. This affects the dead `output.yaml` files, if anyone copies them. | `config_loader.cpp:160-190` |
| Plague configs | `track_by_*` and `age_groups` stop the run at load. | probe run, `simulation.yaml` `output:` |
| `_short` vs full | The only difference that takes effect is `end_date` (`1348-02-01` vs `1349-01-01`). All `config_paths` in `_short` point at `config_plague_fitting/`, so the `_short` copies of schedules, disease etc. are **never read**. | `diff` of both `simulation.yaml` |
| Defaults if the block is fixed but slim keys are left out | Every event type is recorded, with `event_people` lookups, the venue lookup and the population summary. That is close to a full file. | `include/core/config.h:792-805` |
| Time axis | Event `time` is in days since `time.start_date` = `1348-01-01`. The old fitter anchored priest dates at `1348-06-13` and fitted `day_0_shift`. The Evaluator must read `start_date` from the run-dir `simulation.yaml` snapshot (see #5). | `simulation.yaml`, `cost_function.py:62-78` |

## 2. Can the Evaluator get (a), (b), (c)?

Assumes `recorded_event_types: [infections, deaths]` and `save_full_person_details_for: event_people` (§4).

**(a) Per-settlement death dates.** `events/deaths` has `(person_id i32, venue_id i32, time f64)`, 16 B a row (`event_types.h:92-97`). The venue is where the person died, not their home. The old fitter groups by the person's **home** geo unit (`events_analysis._load_person_lookup` merges on `lookups/people.geo_unit_id`; `cost_function.py:34,231-234`). `event_people` writes one `lookups/people` row for each `person_id` of any recorded event (`USER_GUIDE.md:122`, `event_logger.cpp:244-259`), so every dead person has a row, and `geo_unit_id` = `person.geo_unit_id` = home (`event_writer_lookups.cpp:69-78`). This gives:
- Priest deaths: KDE of the death times for each `MBD_Temp_ID`. This is the old method.
- Court rolls: count deaths with `time` inside each `[start, end]` window for the matched settlement.

**Gotcha:** do **not** use `lookups/people.is_dead` or `death_time`. A lookup row is written once, when the person first shows up in a flush (`simulator.cpp:880-892` `takeUnwrittenEventPeople`, `lookups_written_`). For someone infected before they die, the row is a snapshot taken while they were still alive. In the old sample only 271 of 3.85 M dead have `is_dead=1`. Use `events/deaths`.

**(b) Ever infected.** `events/infections` (`person_id, infector_id, venue_id, time, encounter_type_id, …`, 32 B a row, `event_types.h:64-74`). Seed infections are logged too (`infection_seed.cpp:1043`). Use `np.unique(person_id).size`. Reinfection is possible in principle (old sample: 4,721,576 rows, 4,721,409 unique), so `unique` is needed. If the dead are always a subset of the infected, the row count of `lookups/people` gives the same number, but `unique` is safer.

**(c) Whole-world population.** The world file is static, so read it once in the Evaluator's setup: `population/geo_unit_ids` (688,436 × i32, under 1 MB). `np.bincount` gives the per-settlement population as well. This is what the old `prepare_fit` does (`cost_function.py:149-157`, `geo_units_dataframe.py:79-86`). Alternatively, `save_population_summary: true` writes `lookups/population_summary` with one 16 B row for **every** person (`event_writer_lookups.cpp:287-310`), which makes the run self-contained for about 2 MB extra. That is optional.

**Full events h5 not needed.** Symptom changes, the venue lookup, activities and coordinated encounters are not used. In the old sample, `symptom_changes` alone was 444 MB of 1.3 GB.

## 3. Settlement identity: output vs world file

- World file `geography`: 4078 units, levels `['Country', 'County', 'MBD_Temp_ID']` with counts `[1, 5, 4072]`. `geography/ids == arange(4078)`. All 688,436 people have a level-2 home unit (checked).
- The events h5 has no names. `lookups/people.geo_unit_id` is an index into the world's `geography/ids`, so the name is `metadata/names/geography[geo_unit_id]` (e.g. `TEMP000107`), and the old fitter joined it to the priest CSV's `MBD_Temp_ID` (`cost_function.py:33`).
- Priest CSV `Deaths_cleaned_with_nearest_manor_and_distance.csv`: 4,902 rows over 3,444 settlements. **Only 1,083 rows (752 settlements) fall inside the South-West world** (checked). The other rows must be filtered out, or they count as "no simulated deaths" and are skipped silently (`cost_function.py:241-247`).
- Court rolls `df_total_clean.csv`: `Manor`, `MDR_ID` (e.g. `F237536`), lat/lon, `Date`, `Total Deaths`. There is no `MBD_Temp_ID`, so a nearest-settlement step is needed, using `geography/latitudes,longitudes` at level 2 (as was done for the priests). That is data preparation for the Evaluator.

## 4. Suggested `output:` block (config only, not a source edit)

```yaml
output:
  stats_interval_days: 1
  flush_interval_days: 7
  max_event_buffer_size: 1000000
  compression_level: 6
  recorded_event_types: [infections, deaths]
  save_full_person_details_for: event_people
  save_person_activities_for: none
  save_venue_lookup: false
  save_population_summary: false   # true = self-contained denominators (~2 MB)
```

Also fix `schedules.yaml` `schedule_csv`, and either delete `config_plague_fitting_short` or keep it only as a `time.end_date` override. These are JUNE2 config edits and fall to the owner of the templates (see #16: the JUNE2 backend's template configs own the output block).

## 5. Sizes and read cost

| | Old sample (whole England, 4.75 M people, old JUNE2) | South-West slim, worst case (688 k people, all infected) |
|---|---|---|
| File | 1.31 GB | under ~60 MB (est.) |
| `events/deaths` | 3.85 M rows, 62 MB | ≤688 k rows, ≤11 MB |
| `events/infections` | 4.72 M rows, 106 MB | ≤688 k rows, ≤16 MB |
| `lookups/people` | 4.72 M rows × 136 B, 171 MB (+76 MB `people_properties`) | ≤688 k rows, ≤25 MB |
| `lookups/population_summary` | 13 MB | 0 (off) or ~2 MB |
| Read: deaths / infections.person_id / people(id, geo) | 2.2 s / 20.2 s / 18.4 s | ~1 s total (est.) |

- The estimates scale the old sample's compressed bytes per row (deaths 16 B, infections 22 B, people 36 B) to 688 k people.
- The old sample is slow because it is stored in **24-row chunks** (`events/deaths.chunks == (24,)`). The current writer uses `min(n, 100000)`-row chunks with gzip (`event_writer_detail.h:87-95`), and the merged file uses 100k chunks with gzip 6 (`event_merger.h:107-111`, `event_merger_lookups.cpp:81-83`). Reads are therefore bounded by decompression, not by chunk overhead.
- Read only the fields needed: `f["events/infections"].fields("person_id")[:]`, `f["lookups/people"].fields(["person_id","geo_unit_id"])[:]`.

## 6. JUNE2 change (suggestion only, optional)

None is needed. Two optional changes would make the output slimmer or more robust:
1. Update `lookups/people.is_dead` and `death_time` at the final write, or drop them, so stale values cannot mislead readers (§2 gotcha).
2. A "home geo unit" column on `DeathEvent`, i.e. `(person_id, venue_id, home_geo_unit_id, time)`. This would remove the lookup join and allow `save_full_person_details_for: none` if (b) came from a scalar, e.g. a `/metadata/summary/ever_infected` count. It would also cut out the ≤25 MB `lookups/people`. It is only worth doing if per-run file size matters on NCC.
