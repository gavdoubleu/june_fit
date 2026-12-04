# JUNE2 run CLI and slim events output

Resolves #5. Sources: local checkouts of `JUNE2` (HEAD `c546353`), `june_analysis`, `my_june` (paths relative to each repo root). Read only.

## TL;DR

- CLI: `disease_sim --world W --config S [--seed N] [--runs-dir D] [--run-id ID] [--days N] [--infection_seeds F] [--restart-from C]`. `--world` is **required** and missing from the idea.md template. `--runs-dir` alone gives `D/<UTC timestamp>/`, so also pass `--run-id`.
- No engine option filters event types or columns. Every event table is always written. A "slim events file" has to be a **post-run extraction step** that writes (day, XLGU, event) counts. That is KB to MB. The raw `simulation_events.h5` stays GB-scale for a national run.
- Deaths by XLGU: `events/deaths`, joined on `person_id` to the person's home `geo_unit_id` (SGU), then rolled up to XLGU using the world hierarchy. Hospital admissions by nation: `events/hospital_admissions`, same join, then XLGU to nation.
- `start_date` is only in `simulation.yaml` (`time.start_date`). It is not in the events file or as a top-level manifest field. The run dir holds a snapshot copy of it. Event `time` is days since `start_date`.
- The fit parameter lives at `disease.transmission.max_infectiousness.scale` in `my_june/configs/config_2020_covid/disease.yaml:351-355`. It is a lognormal with `s: 0.5, loc: 0, scale: 1`.

## 1. Run CLI

`disease_sim` is built from `src/main.cpp` (`CMakeLists.txt:248`). Its options are parsed with `getopt_long` and are long options only (`src/main.cpp:100-109`):

| Flag | Notes |
|---|---|
| `--config` | Required. Path to `simulation.yaml` (`main.cpp:154-160`). |
| `--world` | Required. World HDF5 (`main.cpp:154-160`). |
| `--seed` | 0..2^32-1. Overrides `random_seed` in the config (`main.cpp:121-124, 220-223`). **`--seed 0` means auto-generate a random seed** (`main.cpp:225-232`), so the fixed seed must be non-zero. |
| `--runs-dir` | Default `runs` (`main.cpp:90`). |
| `--run-id` | Default is a UTC timestamp. The run path is `runs_dir/run_id`, and events go to `run_path/simulation_events.h5` (`main.cpp:189-197`). |
| `--days` | Caps the length, ignoring `end_date`. |
| `--infection_seeds`, `--restart-from` | Override the seed file; resume from a checkpoint. |

Realistic template for `fit.yaml`:

```
mpirun -n {ranks} disease_sim --world {world} --config {config}/simulation.yaml \
  --runs-dir {trial_dir} --run-id run --seed {seed}
```

This writes to `{trial_dir}/run/`. The evaluator's `--run-dir` is then `{trial_dir}/run`.

### Gotchas for the frame

- **Config paths are relative to the working directory, not to the config file.** `config_paths.*` in `simulation.yaml` are opened as written (`config_loader.cpp:104-130, 551-567`). `my_june` writes them as `configs/config_2020_covid/...` (`simulation.yaml:5-17`), i.e. relative to the `my_june` root. Some nested files instead resolve relative to their own YAML file (disease outcome CSV, `disease_loader.cpp:788-789`; policies, `policy_loader_transmission.cpp:225`). If the frame renders templates into a trial dir and runs from the `my_june` root, `simulation.yaml` will still point at the **unrendered** originals. Options: (a) the frame makes `config_paths` absolute or points them at the trial dir when it renders; (b) render the whole tree at the same relative layout and set the working dir (and data symlinks) to match.
- **Unknown keys are fatal.** `loadSimulation` rejects any top-level key outside `time, config_paths, random_seed, verbose, output, partial_presence, checkpoint` (`config_loader.cpp:575-578, 528-546`). `my_june/configs/config_2020_covid/simulation.yaml:38-40` has `regional_risk:`, which the current JUNE2 (`c546353`) would reject. The validation run (idea.md §g) should catch this. Fix the config before fitting.
- **Turn off checkpoints for fit runs.** `checkpoint.enabled: true` with three `on_dates` (`simulation.yaml`, checkpoint block) writes checkpoint dirs into every run dir.
- MPI per-rank shards (`simulation_events_rank<r>.h5`) are merged into one file on rank 0 (`main.cpp:333-356`). In the sample `JUNE2/runs/20260924-224959/` the shards were left behind (about 1.7 GB next to a 1.5 GB merged file). The frame or evaluator should delete them.

### Manifest

`run_dir::snapshotRun` (`include/utils/run_dir.h:142-240`) writes `manifest.yaml` with: `run_id`, `started_utc`, `mpi_size`, `hostname`, `git_sha`, `git_dirty`, `cli_args`, `config_root`, `lineage.{world_path, effective_random_seed, resumed_from}`, and `files[]` (`original`, `snapshot`, `size`). Every config and data file that was loaded is copied into the run dir. This covers part of the frame's "record params, seed, hash" step (effective seed and git SHA), but not the fit parameter values.

## 2. Events output and what can be limited

Output keys are under `output:` in `simulation.yaml` (`config_loader.cpp:174-202`; defaults at `include/core/config.h:776-786`):

| Key | Default | Effect |
|---|---|---|
| `save_full_person_details` | `infected_only` | `lookups/people` plus `people_properties/*`. Choices are `none`, `all`, `infected_only` (`event_writer_lookups.cpp:46-57`). |
| `save_person_activities` | `none` | `lookups/person_activities`. |
| `save_population_summary` | `true` | `lookups/population_summary` and `population_networks` for the **whole** population. |
| `save_coordinated_encounters` | `false` | Largest dataset. Already off in `my_june`. |
| `compression_level` | 6 | gzip. |

Follow events are switched by each follow rule's `log:` in `coordinated_encounters.yaml` (`config_loader_encounters.cpp:425`). `my_june` has `log: true` (`coordinated_encounters.yaml:102`).

Written **unconditionally** (`src/utils/event_logging/event_writer.cpp:82-127`):
- `events/infections`, `symptom_changes`, `deaths`, `hospital_admissions`, `icu_admissions`, `hospital_discharges`, `vaccinations`, `relationships`, `campaign_days`;
- `lookups/venues` (every venue, 204 B a row).

There is no per-event-type or per-column switch.

**Sizes observed** (`JUNE2/runs/20260924-224959`, about 630k-person world, storage after compression):
- follows 568 MB;
- coordinated_encounters 721 MB;
- symptom_changes 14 MB;
- infections 6 MB;
- people_properties about 8 MB each ×7;
- deaths 4.8k rows, 66 kB;
- hospital_admissions 28k rows, 0.3 MB.

Total 1.5 GB, nearly all of it follows and encounters.

**Minimum engine config for fitting:**
- `save_coordinated_encounters: false`;
- follow `log: false`;
- `save_person_activities: none`;
- `save_population_summary: false`;
- `save_full_person_details: infected_only` (needed for the person to geo join);
- checkpoints off.

The rest is dominated by infections, symptom changes and the infected-people lookup. These scale with the number of infections, so at national scale expect hundreds of MB to a few GB.

**Slim file:** produce it after the run, from deaths and admissions only. One row per event is (day `int16`, xlgu `uint8`, kind `uint8`), about 4 B. Tens of thousands of deaths and about 10^5 admissions comes to under 1 MB. Daily counts (about 180 days × 11 XLGU × 2 series) come to a few kB. Keep the slim file and delete or skip the raw h5. This matches idea.md §d, "rescore, not rerun", as long as the slim file keeps per-event (day, XLGU) rather than a single derived series.

## 3. Event types for the targets

Schemas: `include/utils/event_logging/event_types.h`, `event_schemas.h`.

- **`events/deaths`**: `person_id, venue_id, time`.
  - Logged once per death, at the first fatal transition time (`src/epidemiology/epidemiology.cpp:160-172`).
  - `venue_id` is the venue the person was at, not their home.
- **`events/hospital_admissions`**: `person_id, hospital_id, time, reason`.
  - Logged on the first entry into a hospitalised or ICU stage (`epidemiology.cpp:88-99`). `reason` is `hospitalised` or `intensive_care`, so a direct ICU entry counts as one admission, not two.
  - Despite its name, `hospital_id` is `current_venue_id` at transition. Do not use it for geography.
- `time` is a double in days since `start_date` (`include/simulation/simulator.h:123`).

**Geography.** `lookups/people.geo_unit_id` is the person's home at SGU level (`include/core/types.h:303`). ONS regional deaths are by area of usual residence, so join on the person, not the venue (`my_june/CONTEXT.md:149-155`). `june_analysis` `load_geo_events` coalesces venue then person (`june_analysis/CONTEXT.md:82-108`), which would put hospital deaths at the hospital's location. **Use the person source only.**

The events file holds no geo hierarchy (its registries are only activities, encounter types, symptoms and follow rules; `event_writer.cpp:136-170`). SGU to XLGU needs the world file's hierarchy (Rollup, `june_analysis/CONTEXT.md:59-75`). The mapping is static per world, so precompute an `sgu_id → xlgu` table once and pass it in the evaluator settings. XLGU to nation: the 9 English regions map to England, plus Wales and Scotland (`my_june/CONTEXT.md:9-35`).

`lookups/people` under `infected_only` covers every person in the run's infection events (`simulator.cpp:778-792`). That includes everyone who dies or is admitted, so `save_population_summary` is not needed for the join.

## 4. `start_date`

`simulation.yaml` → `time.start_date` (`config_loader.cpp:580-585`; for `my_june`, `2020-02-01` at `simulation.yaml:1-3`). It is not written to the events h5 or to a top-level manifest field. The evaluator reads it from the snapshot copy: `manifest.yaml` `files[]` → the `simulation.yaml` entry → `snapshot` path inside the run dir. Note that `--days` changes `end_date` but never `start_date` (`main.cpp:241-250`).

## 5. `transmission.max_infectiousness.scale`

`my_june/configs/config_2020_covid/disease.yaml`: `disease:` (l.1) → `transmission:` (l.338) → `max_infectiousness:` (l.351) → `scale: 1` (l.355). It is parsed as a distribution (`disease_loader.cpp:582-584`). With `type: lognormal, s: 0.5, loc: 0`, `scale` is the median, so a uniform multiplier on it scales every person's peak infectiousness. The template becomes `scale: {{ infectiousness_peak }}`. The commented `max_infectiousness: 0.5` lines (l.389 onwards) are the Stage-Driven mode and are not live.

## Open points

- The `regional_risk` key in `my_june` `simulation.yaml`: delete it or restore engine support? Must be settled before the validation run.
- Config path rewriting strategy for rendered trials (§1, option a or b). This belongs to the frame or `render` ticket.
- Who writes the slim file: the evaluator (simplest, keeps the frame generic) or a separate extractor step in the sbatch script.
