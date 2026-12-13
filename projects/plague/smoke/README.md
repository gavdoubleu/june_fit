# Plague local smoke run

> **Stale: southwest world.** Historical record only. Configs, seeds (`TEMP005602`) and outputs here belong to `Medieval/world_state_medieval_with_fairs_southwest.h5`; do not score or run against the lay-subsidies world. Current runs: [`full_world/`](full_world/README.md).

Answers [Smoke-run the plague config locally on the southwest world](https://github.com/gavdoubleu/june_fit/issues/40). Run 2026-12-10.

## What ran

- JUNE2 `slim-events-output` at `4589299`, serial (`mpi_size: 1`), 14-core laptop.
- World: `~/Documents/MAY2/MAY/output/Medieval/world_state_medieval_with_fairs_southwest.h5` (688,436 people, 282,485 venues).
- Config: `config/` here, a copy of `JUNE2/configs/config_plague_smoke/` (untracked in JUNE2, like the other plague configs). Made from `config_plague_fitting_short` (1348-01-01 → 1348-02-01). Full diff: `config.diff`.

```bash
cd ../JUNE2
./build/disease_sim \
  --world ~/Documents/MAY2/MAY/output/Medieval/world_state_medieval_with_fairs_southwest.h5 \
  --config configs/config_plague_smoke/simulation.yaml \
  --runs-dir <dir> --run-id seed<N> --seed <N>
```

Paths in the config are relative to the JUNE2 root, so run it from there.

## Config changes needed to load

`config_plague_fitting_short` fails at load on `slim-events-output`. Edits, in the order the loader hit them:

| File | Change | Why |
|---|---|---|
| `simulation.yaml` | `config_paths` → `config_plague_smoke/`; `output:` rewritten: `recorded_event_types: [infections, deaths]`, `save_full_person_details_for: event_people`, `save_venue_lookup: false`, `save_population_summary: true` | Old keys (`track_by_*`, `age_groups`) rejected. Slim block per the output research (#39). |
| `output.yaml` | deleted | Not referenced by anything. |
| `schedules.yaml` | `schedule_csv` → local copy; merchant `selection` → never-match (`age < 0`) | CSV path was dead. World has no `occupation` property: merchant now comes from the CSV only. |
| `schedules.csv` | new: from `my_june/configs/config_plague/schedules.csv` (same as every `config_plague_*` copy), `traveller`/`sailor` columns and their two rows dropped | `_short` schedules.yaml defines only `standard_worker`, `merchant` (+ trip types). |
| `infection_seeds.yaml` | `bulk_csv` → local copy; `default_seed_past_infections` removed | Old path `data/bulk_seeds_plague.csv` does not exist; key no longer known. |
| `bulk_seeds_plague.csv` | new: from `JUNE2/data/data_plague/bulk_seeds_plague.csv`, date **1348-06-02 → 1348-01-02** | Original seed falls outside the January window: zero infections. Smoke-only change. |
| `performance.yaml` | `precompute_schedules`, `track_active_infections_only` removed | Unknown keys. |
| `parallel.yaml` | `communication`, `output` blocks removed | Unknown keys. |
| `vaccines.yaml` | reduced to `enabled: false` | Old campaign keys (`daily_coverage`); vaccination off anyway. |
| `coordinated_encounters.yaml` | reduced to `enabled: false`, `encounters: []` | `log_commitments` unknown; encounters off anyway. |
| `activity_preferences.yaml` | `profiles: []` | Modern template (`leisure`, gym, pub): the world has none. |
| `disease_plague.yaml` | `default_lowest_stage`, `max_mild_symptom_tag`, `stay_at_home_stage`, `severe_symptoms_stay_at_home_stage` removed | Unknown keys; engine never used them (JUNE2 `b13137a`). |
| `contact_matrices.yaml` | zero-contact `fomite` matrix per venue type (same bins); `allow_default_matrix: true` | Every mode of a venue type must share bins. Old engine borrowed the default silently for fair, guest_house, lords_land, market, monastic_house. |

No JUNE2 source change.

## Results

| | seed 1348 | seed 1349 |
|---|---|---|
| Wall time | 49 s | 40 s |
| Peak RSS | 0.95 GB | 0.95 GB |
| Output `simulation_events.h5` | 24.4 MB | 24.4 MB |
| Ever infected (incl. 100 seeds) | 1,935 | 1,982 |
| Deaths | 1,295 | 1,313 |
| Settlements with a death | 22 | 21 |
| Max deaths in one settlement | 206 | 200 |
| First / last death (days from start) | 8.9 / 31.0 | 8.6 / 31.0 |

Load time and time per day not split out. A full year is unmeasured: cost grows with active infections.

Seed noise, first look: totals differ by 1–2 % between the two seeds. One pair, early epidemic, single seeding site: not enough to settle the seed policy.

## Outputs

- Full runs (gitignored, local): `data/plague_smoke/seed1348/`, `seed1349/`, each with `simulation_events.h5`, `manifest.yaml`, the config snapshot, the run log and `/usr/bin/time -v` output.
- Fixture: `fixture/seed<N>_slim.h5`, ~3 MB each, same file minus `/lookups/population_networks`. Removed (stale world); in git history before the plague branch merge.

`/lookups/population_networks` is 21 MB of the 24 MB, written for every run with no config switch. A JUNE2 suggestion: an `output.save_population_networks` flag.

## Flags for later tickets

- **Fit parameters and templates:** the four `config_plague_*` copies disagree on `schedules.yaml` (the `_short` one has no `traveller`/`sailor`; `config_plague_fitted_3`/`norat` have both plus `freeze_in_place`). The world carries `traveller` and `sailor` properties. Pick one before templating.
- **Fit parameters and templates:** seed date and size (`1348-06-02`, 100 at `TEMP005602` here) and the run window are open.
- **Fit parameters and templates:** the loader rescales curves so that their peak equals `max_infectiousness` (debug lines like `set max_infectiousness: 0.02 in YAML to match previous behaviour`). Values carried over from old fits do not mean the same thing.
- **Fit parameters and templates:** default contact matrix (`all`, 1.0) is used for five venue types and for all modes there, including fomite.
