# Plague rat-coupled smoke run on the lay-subsidies world

For [Smoke-run the rat-coupled config on the full world](https://github.com/gavdoubleu/june_fit/issues/58). Done 2026-12-13: runs end to end; epidemic takes off and covers England; cost below.

## What runs

- JUNE2 pin `sticky-venues-port` `a5fe82d` (`../JUNE2-sticky/build-sim/disease_sim`), serial.
- World: `Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` (3.57 M people) and its calendar CSVs.
- Config: `config/` here, as used by the full runs; copy to `JUNE2-sticky/configs/config_plague_full_smoke/` and set `end_date` and the rats `output.directory` per run. Base: [visit schedules config](../visits/). Diff: `config.diff`. Window 1348-06-01 → 1350-03-01.
- Rats plugin: Rats `a6aa897` plus uncommitted `stepper.cpp` edit (zero states below 1e-30), rebuilt in `Rats/Simulation/cpp/build-claudepp/` against the **claudepp** HDF5 1.14 and yaml-cpp, because `disease_sim` links those. The `build/` plugin links june2 HDF5 (`.so.320`): a mismatch.

## Changes from the visits config

| File | Change |
|---|---|
| `simulation.yaml` | `compartmental_model_sidecar` added; paths → this config; end 1350-03-01 |
| `rats_plugin_sidecar.yaml` | graph → `rat_network_sparse_lay_subsidies.h5` (absolute path); plugin → `build-claudepp` |
| `rats_plugin.yaml` | from `data/rat-network/` (round-down 0.5), plus `stochastic_flea_infection: true` (as `fitted_3`); absolute input paths; `output.directory` per run (`<run_id>` is a placeholder) |
| `init_config.yaml` | from `data/rat-network/` (seed node 360638) |
| `policies.yaml` | `freeze_traveller_when_sick` restored, selector `properties.num_travel_days` |
| `calendar_events_no_unhosted_lodging.csv` | lay-subsidies `calendar_events.csv` minus the 11 in-window `Fair_lodging` events without a guest_house; `calendar_events_file` points here (as the full runs). Month-1 run used the original |
| `bulk_seeds_plague.csv` | `TEMP005602` → `S006617` (Weymouth) |

## Start-up venue check

Fails over the full window: `Fair_lodging` events hosted at settlements with no `guest_house` (11 in the window, 30 in the whole calendar; 4 settlements: `R000064`, `R000029`, `S008996`, `S005294`). The month-1 run (1348-06) passes. Workaround for the smoke run only: `drop_unhosted_events.py` writes a calendar copy without them; point `calendar_events_file` at it. **Superseded** 2026-12-13: the world builder now gives every lodging host somewhere to sleep, and the rebuilt world passes the check ([fair-lodging-fallback.md](../../data/fair-lodging-fallback.md)).

## Results

Runs: month 1 (seed 1348, end 1348-07-01, original calendar) and full window (seeds 1348, 1349, calendar without the 11 unhosted events). Full runs ran concurrently, `OMP_NUM_THREADS=7` each, so wall time is inflated. Data: `june_fit/data/plague_full_smoke/` (gitignored).

| | month 1 (1348) | full 1348 | full 1349 |
|---|---|---|---|
| exit | 0 | 0 | 0 |
| wall | 14 m | 3 h 47 m | 3 h 39 m |
| peak RSS | 7.9 GB | 8.0 GB | 7.9 GB |
| `simulation_events.h5` | 114 MB | 1.2 GB | 1.1 GB |
| rats dir (`state.bin`) | 1.25 GB | 2.1 GB | 2.1 GB |
| infections (incl. 100 seeds) | 1,534 | 1,845,577 | 1,774,793 |
| deaths (% of 3.57 M) | 775 (0.02 %) | 1,729,477 (48.4 %) | 1,663,754 (46.6 %) |
| respiratory / animal bite / rat flea | 1,024 / 314 / 96 | 1.53 M / 317 k / 704 | 1.47 M / 304 k / 712 |
| settlements with a death | 103 | 20,390 | 19,740 |
| northmost death | lat 54.66 (456 km) | lat 55.78 (574 km) | lat 55.78 (574 km) |

- Log: `[plague_rats] round-down: on, 7 compartments, threshold 0.50` in every run.
- **Takeoff:** yes at initial values. Weekly infections 118, 168, 319, 643 … in month 1.
- **Peak:** seed 1349 peaks Dec 1348 (350 k deaths/month); seed 1348 has a broad plateau Oct 1348 to Mar 1349 (130 to 195 k/month). Seed noise in shape, not in final size (48 % vs 47 %).
- **Not over by `end_date`:** about 1 to 4 k deaths/month and about 600 infections/week in Feb 1350.
- **Spread north:** sailors infected at Weymouth guest houses take it home in weeks 1 to 2, up to about 450 km (lat 54.7) in June 1348. By Mar 1349 it is beyond lat 55 everywhere. The median death is 215 to 220 km from Weymouth.
- **Rats barely matter:** about 700 rat-flea infections out of 1.8 M. Human-to-human respiratory spread dominates (83 %). Attack rate about 47 % is far above targets: initial values need a revisit.
- **Freeze policy:** no crash. Traveller deaths (seed 1348): 438 at guest_house and 8 at fair, consistent with freezing at the last overnight venue; 1,707 at household. Sailors (`num_travel_days = 0`) are not frozen: 206 sailor deaths, all at household.
- Activity log shows `no_venue` counts (1,199 in month 1, 3,572 by day 129); not investigated.

## Scripts

- `run.sh <run_id> <seed> <config dir name>`: one run under `/usr/bin/time -v`.
- `summarise_run.py <run_dir> <world.h5>`: totals, modes, monthly deaths, spread from Weymouth, where deaths happen by schedule type.
- `drop_unhosted_events.py <world.h5> <calendar_events.csv> <out.csv>`: superseded, not needed with the 13 Dec world.
