# Plague rat-coupled smoke run on the lay-subsidies world

For [Smoke-run the rat-coupled config on the full world](https://github.com/gavdoubleu/june_fit/issues/58). **In progress:** config only; results to follow.

## What runs

- JUNE2 pin `sticky-venues-port` `a5fe82d` (`../JUNE2-sticky/build-sim/disease_sim`), serial.
- World: `Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` (3.57 M people) and its calendar CSVs.
- Config: `config/` here, a copy of `JUNE2-sticky/configs/config_plague_full_smoke/` (untracked in JUNE2). Base: [visit schedules config](../visits/). Diff: `config.diff`. Window 1348-06-01 → 1350-03-01.
- Rats plugin: Rats `a6aa897` plus uncommitted `stepper.cpp` edit (zero states below 1e-30), rebuilt in `Rats/Simulation/cpp/build-claudepp/` against the **claudepp** HDF5 1.14 and yaml-cpp, because `disease_sim` links those. The `build/` plugin links june2 HDF5 (`.so.320`): a mismatch.

## Changes from the visits config

| File | Change |
|---|---|
| `simulation.yaml` | `compartmental_model_sidecar` added; paths → this config; end 1350-03-01 |
| `rats_plugin_sidecar.yaml` | graph → `rat_network_sparse_lay_subsidies.h5` (absolute path); plugin → `build-claudepp` |
| `rats_plugin.yaml` | from `data/rat-network/` (round-down 0.5), plus `stochastic_flea_infection: true` (as `fitted_3`); absolute input paths; `output.directory` per run (`<run_id>` is a placeholder) |
| `init_config.yaml` | from `data/rat-network/` (seed node 360638) |
| `policies.yaml` | `freeze_traveller_when_sick` restored, selector `properties.num_travel_days` |
| `bulk_seeds_plague.csv` | `TEMP005602` → `S006617` (Weymouth) |

## Start-up venue check

Fails over the full window: `Fair_lodging` events hosted at settlements with no `guest_house` (11 in the window, 30 in the whole calendar; 4 settlements: `R000064`, `R000029`, `S008996`, `S005294`). The month-1 run (1348-06) passes. Workaround for the smoke run only: `drop_unhosted_events.py` writes a calendar copy without them; point `calendar_events_file` at it. **Superseded** 2026-12-13: the world builder now gives every lodging host somewhere to sleep, and the rebuilt world passes the check ([fair-lodging-fallback.md](../../data/fair-lodging-fallback.md)).

## Scripts

- `run.sh <run_id> <seed> <config dir name>`: one run under `/usr/bin/time -v`.
- `summarise_run.py <run_dir> <world.h5>`: totals, modes, monthly deaths, spread from Weymouth, where deaths happen by schedule type.
- `drop_unhosted_events.py <world.h5> <calendar_events.csv> <out.csv>`: superseded, not needed with the 13 Dec world.
