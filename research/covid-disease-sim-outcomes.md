# COVID: what disease_sim records, and at what geography

Resolves #75 (map #73). Sources: local `~/Work/JUNE/JUNE2` on branch `partition-missing-units-error` (HEAD `0072654`, the Hamilton build), the COVID templates in `projects/covid/templates/` (snapshot of my_june `configs/config_2020_covid/`), the GB world `/nobackup/klcn31/covid_fit/gb_2020/world_state_gb_2020.h5` (read with h5py), my_june `analysis/plot_deaths_vs_observed.ipynb`, and a current-writer plague output `/nobackup/klcn31/plague_fit_replay/anthroponotic_43c-trial-0060/run/simulation_events.h5` (for compressed bytes per row). Read only. No simulation was run. JUNE2 paths below are relative to the JUNE2 root.

## TL;DR

- **Output is per-event rows in one merged HDF5 file** (`simulation_events.h5`), not daily aggregates. The only aggregate statistics go to stdout (`simulator_reporting.cpp:59-99`). Every event row has `person_id` and `time` (double, days since `time.start_date`). None carries a geography. Geography comes from joining `person_id` to the person's **home Output Area** (SGU), which rolls up OA → MSOA → LAD → **XLGU**.
- **Hospital admission = one row of `events/hospital_admissions`.** It is written when a person's stage first enters a `hospitalised_stage` (`hospitalised` or `intensive_care`) from outside one (`epidemiology.cpp:104-116`). One row per stay. ICU → back to `hospitalised` does not count again. `events/icu_admissions` is the same for ICU entry.
- **Death = one row of `events/deaths`**, at the time of the first transition into a `fatality_stage` (`dead_home`, `dead_hospital`, `dead_icu`) (`epidemiology.cpp:204-218`).
- **Place of death is not a column.** It can be recovered exactly without recording `symptom_changes`. In `disease.yaml`, both fatal hospital trajectories go through `hospitalised`, and the home one never does. So: died + has an admission row → hospital death. Died, no admission, home residence is a `care_home` → care-home death. Otherwise → home/community death.
- **Daily per-XLGU counts can be built.** Use `floor(time)` → date (from the run's `start_date`). Map `person_id` → home OA via the world file's `population/ids`/`geo_unit_ids`, then OA → XLGU via `geography/parent_ids`. The world has 11 XLGUs: 9 English regions, Wales and Scotland. my_june's notebook already does this rollup for deaths.
- **The current COVID `output:` block would write about 8-9 GB per run.** It sets only four keys, so every default is on: all event types, venue lookup (33.3 M venues), population summary and networks (65 M people), and `event_people` lookups. A slim block (§6) brings it to **about 10 MB** (deaths + admissions), or about 60 MB if infections are kept too.

## 1. What disease_sim records

Recordable tables (`include/utils/event_logging/event_type_names.h:12-20`): `infections, symptom_changes, deaths, hospital_admissions, icu_admissions, hospital_discharges, vaccinations, relationships, follows, treated_paths, tests, drug_courses, campaign_days`, plus opt-in `coordinated_encounters`. The default is all of them (`include/core/config.h:798-800`).

The disease-related rows, all written from `Epidemiology::updateInfectionStates` (`src/epidemiology/epidemiology.cpp:16-251`):

| Table | Fields (struct) | When written |
|---|---|---|
| `events/infections` | `person_id, infector_id, venue_id, time, encounter_type_id, transmission_mode_index, infector_symptom_id, source` (32 B, `event_types.h:64-76`) | Each infection, including seeds |
| `events/symptom_changes` | `person_id, venue_id, time, old_symptom_id, new_symptom_id` (`event_types.h:81-90`, record `245-251`) | Every replayed stage transition (`epidemiology.cpp:90-95`). The stage a person starts in (always `exposed`) is not logged (`:64-67`) |
| `events/hospital_admissions` | `person_id, hospital_id, time, reason char[64]` (`event_types.h:253-258`) | First entry into a hospitalised/ICU stage (`epidemiology.cpp:104-116`). `reason` is `"intensive_care"` if the entered stage is ICU, else `"hospitalised"` |
| `events/icu_admissions` | `person_id, hospital_id, time` (16 B, `event_types.h:106-111`) | First entry into an ICU stage (`:118-126`) |
| `events/hospital_discharges` | `person_id, hospital_id, time, outcome char[64]` (`event_types.h:260-265`) | Leaving the hospital stages. `outcome` is `recovered`, `discharged_to_home` or `other` (= died) (`:128-144`) |
| `events/deaths` | `person_id, venue_id, time` (16 B, `event_types.h:92-97`) | Infection reaches a fatal stage. `time` = earliest fatal transition (`:204-218`) |

Timing: transitions are applied at the end of every time slot, up to `slot_end` (`simulator_timeslot.cpp:95-111`). The logged `time` is the exact trajectory transition time, not the slot end (`epidemiology.cpp:80-95, 207-213`), so daily binning by `floor(time)` is exact.

**`venue_id` / `hospital_id` is where the person was in the slot that just ended, not the hospital.** It is `locations[...]` at the time of the update (`epidemiology.cpp:40-47`), and the hospitalise policy only moves the person from the *next* slot. So the `hospital_id` of an admission row is the pre-admission venue (usually the household), despite its name. A death's `venue_id` is the hospital only if the person had already been placed there. That is usual for `dead_hospital`/`dead_icu`, but it fails when admission and death fall in the same slot. For `dead_home`, the venue is wherever the person was: before 12 Mar no isolation policy applies, and afterwards `isolate_when_severe` has compliance 0.8 (`templates/policies.yaml:140-150`), so it can be a workplace. **Do not use these venue columns for place of death or hospital location.**

Not output: `observed_metrics` (per-venue counts for policy triggers, `include/epidemiology/observed_metrics.h`) are kept in memory only. `stats_interval_days` controls a stdout print (`simulator.cpp:859-862`, `simulator_reporting.cpp:59-99`).

## 2. COVID disease.yaml: stages and transitions

`templates/disease.yaml` `settings`: `fatality_stage: [dead_home, dead_hospital, dead_icu]`, `hospitalised_stage: [hospitalised, intensive_care]`, `intensive_care_stage: [intensive_care]`, `recovered_stage: [recovered]`. Stage categories are read by `src/loaders/disease_loader.cpp:858-874`, and tested by `Disease::isFatalStage/isHospitalisedStage/isICUStage` (`src/epidemiology/disease.cpp:213-226`).

Trajectories (outcome column in `infection_outcome_rates_covid19.csv` → stages):

| CSV outcome | Stages | Admission row? | Death row / stage |
|---|---|---|---|
| `asymptomatic` | exposed → asymptomatic → recovered | no | no |
| `mild` | exposed → mild → recovered | no | no |
| `severe` | exposed → mild → severe → recovered | no | no |
| `hospital` | exposed → mild → hospitalised → mild → recovered | yes (`hospitalised`) | no |
| `icu` | exposed → mild → hospitalised → intensive_care → hospitalised → mild → recovered | yes, once; + ICU row | no |
| `home_ifr` | exposed → mild → severe → dead_home | **no** | `dead_home` |
| `hospital_ifr` | exposed → mild → hospitalised → dead_hospital | yes | `dead_hospital` |
| `icu_ifr` | exposed → mild → hospitalised → intensive_care → dead_icu | yes; + ICU row | `dead_icu` |

Because ICU is in `hospitalised_stage`, `was_in_hospital` stays true through hospitalised → ICU → hospitalised, so a stay gives exactly one admission row (`epidemiology.cpp:75-77, 105-116`). Every admission in this config enters via `hospitalised`, so `reason` is always `"hospitalised"`.

The hospitalise policy `hospitalise_severe_cases` (`templates/policies.yaml:156-161`) sends `hospitalised`/`intensive_care` people to the `medical_facility` activity, which in the GB world points at a `hospital` venue (checked on one person: residence → household, medical_facility → hospital). The world has 145 hospitals.

Care homes: the first four CSV rows are care-home residents (`filter.activities.residence.venue_type == care_home`, ages 65-120). Their `home_ifr` (death without admission) is the "died in place" share (`infection_outcome_rates_covid19.csv:47-62` header notes; ONS care-home place of death). **So "dead_home" means a care-home death for care-home residents, and a home death for everyone else.** No separate care-home death stage exists.

## 3. What the Evaluator should count

- **Hospital admission:** a row of `events/hospital_admissions` (entry into the hospital stages). Alternative from `symptom_changes`: `new_symptom_id == hospitalised` and `old_symptom_id` not in a hospital stage. That is the same thing, at much higher file cost. The model has no hospital-acquired infections and no "diagnosed in hospital" path. Every admission is a community case admitted *because of* COVID. How this compares with the admissions series (NHS England "admissions + inpatient diagnoses", Scotland/Wales definitions) belongs to the data-series ticket: the model figure is closest to "admitted with COVID, excluding nosocomial".
- **Death:** a row of `events/deaths`. It is the true time of death of an infection on a fatal path, with no reporting lag and no testing cut-off. That matches an occurrence-date, death-certificate series (ONS/NRS "involving COVID-19"). my_june's notebook already compares `events/deaths` per XLGU with `ukhsa_archive_nso_daily` (occurrence, involving) and draws a 4486/4763 underlying-cause ratio on the GB panel only (`my_june analysis/plot_deaths_vs_observed.ipynb`, cells 2, 6, 15). It does not match "within 28 days of a positive test" (there is no testing in this config).
- **Place of death** (exact, from deaths + admissions + world):

  | Condition | Place |
  |---|---|
  | `person_id` also in `hospital_admissions` (this infection) | hospital (`dead_hospital` or `dead_icu`; ICU split via `icu_admissions`) |
  | not admitted, residence venue type `care_home` | care home |
  | not admitted, residence `household` | home / community |

  This rests on the trajectory structure in §2. If a home-death path ever gained a hospital stage, or a hospital path lost one, it would break. The alternative is to record `symptom_changes` and read the `new_symptom_id` of the fatal transition (names in `/metadata/registries/symptoms`, `event_writer.cpp:177-178`).
- **End censoring:** admissions or deaths after `time.end_date` are absent. Admissions near the end that later die are not a problem for either count.
- **Reinfection:** `immunity.level: 0.95`, so a second infection (and a second admission) is possible but rare. Admissions per person are not deduplicated.

## 4. Geography

- Events carry no geography. `lookups/people.geo_unit_id` (if written) and the world file's `population/geo_unit_ids` give the person's **home** geo unit (`event_writer_lookups.cpp:76`). In the GB world it is always level 3 (all 65,038,316 people checked).
- GB world levels (`metadata/registries/geo_levels`): `XLGU` (0, 11 units), `LGU` (1, 363: local authorities), `MGU` (2, 8,598: MSOA/IZ codes `E02…`), `SGU` (3, 235,243: Output Areas `E00…`). `geography/parent_ids` links each level to the one above. `geography/ids == arange`.
- XLGU names: London, North West, Yorkshire and The Humber, North East, West Midlands, East Midlands, South West, East of England, South East, Wales, Scotland. Nation = the nine English ones / Wales / Scotland.
- **`person_id` is not a row index**: `population/ids` is not `arange` (first ids `2038745, 3845573, …`). Build the map from `population/ids` + `population/geo_unit_ids` (2 × 65 M int32 = 520 MB, read once in Evaluator setup), or precompute a person → XLGU array once and store it beside the Data.
- Care-home residents: `activity_mappings/activity_map/activity_data` rows are `(person_id, activity_index, venue_id, subset)` (activity 4 = `residence`). `venues/types` indexed by `venue_id` (`venues/ids == arange`) gives `care_home` (12,585 venues) vs `household`. The table is 950 M rows (15 GB), so derive the care-home resident set **once** (offline) and keep it as a small id list. Do not do it per Trial. Alternatively, `save_person_activities_for: event_people` writes residence rows for event subjects only.
- Hospital geography (by provider, if a series is by trust or region of treatment) is **not** in the output (see §1). It would need the person's `medical_facility` venue from the world's activity map, then that venue's `venues/geo_unit_ids` (level 2 for hospitals).

So **daily × XLGU** (and LGU, MSOA, OA) counts for deaths, admissions, ICU admissions and place of death can be built from per-event rows plus static world lookups.

## 5. Size for a 65 M-person, 6-month run

Compressed bytes per row are measured on the plague file above (same writer: 100 k-row chunks, gzip 6): deaths 13.2 B, infections 10.3 B, `lookups/people` 9.9 B, `population_summary` 3.1 B. `lookups/people_properties/*` are variable-length string datasets written **unchunked and uncompressed**. Each costs 16 B a row in references plus a global-heap string. In the plague file these account for about 950 MB of its 1.54 GB (about 40 B per person per property). The GB world has 7 person properties (`cohabiting_couple, comorbidities, ethnicity, friendships, relationship_status, sexual_orientation, work_mode`).

Volume assumptions (first wave GB, to end of July): about 60 k deaths, about 150 k admissions, about 4-7 M infections, about 2.2 symptom transitions per infection.

| Table | Rows | Est. size |
|---|---|---|
| `events/deaths` | ~60 k | ~1 MB |
| `events/hospital_admissions` (80 B raw, mostly zero `reason`) | ~150 k | ~2-4 MB |
| `events/icu_admissions` | ~20 k | <1 MB |
| `events/infections` | 4-7 M | 40-70 MB |
| `events/symptom_changes` | 9-15 M | ~100-200 MB (est.) |
| `lookups/people` + 7 properties, `event_people`, if infections recorded | 4-7 M people | ~1.2-2 GB |
| same, deaths + admissions only | ~200 k people | ~60 MB |
| `lookups/venues` (`save_venue_lookup`, 204 B raw a row) | 33.3 M | hundreds of MB |
| `lookups/population_summary` | 65 M | ~200 MB |
| `lookups/population_networks` (written with the summary) | per network edge | large (plague: 110 MB for 3.6 M people) |

The current `templates/simulation.yaml` `output:` sets only `stats_interval_days, flush_interval_days, max_event_buffer_size, save_coordinated_encounters`, so everything else takes its default (`config.h:796-820`): all event types, `event_people` lookups, venue lookup, population summary. That matches the **8-9 GB per run** that my_june's notebook reports for its full-GB runs (cell 2). With MPI, per-rank files are merged and then deleted (`config.h:807-809`), so for a while the peak on disk is about twice that.

## 6. Suggested `output:` block (config only)

```yaml
output:
  stats_interval_days: 1
  flush_interval_days: 7
  max_event_buffer_size: 1000000
  compression_level: 6
  recorded_event_types: [deaths, hospital_admissions, icu_admissions]  # + infections if a diagnostic wants them
  save_full_person_details_for: none        # geography from the world file, not /lookups/people
  save_person_activities_for: none
  save_venue_lookup: false
  save_population_summary: false
  save_coordinated_encounters: false
```

About 5-10 MB per run, or about 60 MB with `infections`. The Evaluator needs, from the world, built once: person_id → XLGU and the care-home resident set. It also needs `time.start_date` from the run's `simulation.yaml` snapshot, because the Ignition offset moves the start (`projects/covid/CONTEXT.md`). If the Evaluator should be self-contained from the run dir alone, `save_full_person_details_for: event_people` with deaths + admissions only costs about 60 MB, mostly the 7 string property columns.

## 7. Open points / possible JUNE2 changes (not made)

1. The `hospital_id` of admission, ICU and discharge rows is the pre-admission venue, not a hospital (`epidemiology.cpp:40-47, 112, 122`). This is a naming bug, or at least a trap. Logging the person's `medical_facility` venue would give hospital-of-treatment geography.
2. `deaths` has no stage column. A `death_stage` (fatal symptom id) field would make place of death independent of trajectory structure.
3. `lookups/people_properties` are written uncompressed and unchunked, and dominate lookup cost. An option to skip them, or compress them, would make `event_people` lookups cheap.
