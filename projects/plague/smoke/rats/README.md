# Plague rat-coupled local smoke run

> **Stale: southwest world.** Historical record only. Configs, seeds (`TEMP005602`) and outputs here belong to `Medieval/world_state_medieval_with_fairs_southwest.h5`; do not score or run against the lay-subsidies world. Current runs: [`full_world/`](../full_world/README.md).

Answers [Smoke-run the rat-coupled plague config locally](https://github.com/gavdoubleu/june_fit/issues/45). Run 2026-12-10.

## What ran

- JUNE2 `slim-events-output` at `4589299`, serial, 14-core laptop. The full runs used a **scratch build with a one-line guard** (`june2_hop_end_guard.diff`): stock JUNE2 crashes on day 6 (see below).
- World: `~/Documents/MAY2/MAY/output/Medieval/world_state_medieval_with_fairs_southwest.h5` (688,436 people).
- Config: `config/` here, a copy of `JUNE2/configs/config_plague_rats_smoke/` (untracked in JUNE2). It was made from `config_plague_fitted_3`, with values from [Plague Fit parameters and templates](https://github.com/gavdoubleu/june_fit/issues/43): curves normalised to peak 1; multipliers `animal_bite` 0.015, `respiratory` 0.05, `rat_flea_bite` 1.5; deposition 0.05 on 3 stages. Seed: 100 exposed at `TEMP005602` on 1348-06-02. Full diff: `config.diff`.
- Rats plugin: `Black_Death/Rats/Simulation/cpp/build/libplague_rats_june_plugin.so` (Rats_cpp `376752e`, built 2026-10-09).

```bash
cd ../JUNE2
./build/disease_sim --world <world.h5> \
  --config configs/config_plague_rats_smoke/simulation.yaml \
  --runs-dir <dir> --run-id <id> --seed <N>
```

The rats output directory (`results/rats_smoke/`, relative to the JUNE2 root) must exist beforehand: the plugin does not create it.

## Config changes needed to load

On top of the fixes from the [non-rat smoke run](../README.md) (`performance`, `parallel`, `vaccines`, `activity_preferences`, `disease_plague` stale keys, merchant `occupation` selector → never-match):

| File | Change | Why |
|---|---|---|
| `simulation.yaml` | `config_paths` → this dir (they pointed at `config_plague_fitted/`, not `_3`); slim `output:` block; 1 month (full: `end_date` 1350-03-01) | Stale paths/keys |
| `output.yaml` | deleted | Unreferenced |
| `disease_plague.yaml` | tab-indented comments dropped; 4 stale `settings` keys removed; curves normalised, multipliers set | YAML would not parse; #43 values |
| `schedules.yaml` | `coordinated_invitee_only_activities` removed | Only on `fork/sticky_venues` |
| `schedules.yaml` | sailor/traveller selection `num_*_days` → `properties.num_*_days` | Selector form |
| `coordinated_encounters.yaml` | `log_commitments`, `hop_schedule` removed; CSV paths → this dir | `hop_schedule` only on `fork/sticky_venues`: med/far encounters now resolve in place, with no day_trip/long_trip hop |
| `social_contacts_*_rates.csv` | `filter.num_*` → `filter.properties.num_*`; `occupation` column and merchant rows dropped | Merchants get the default rate |
| `contact_matrices.yaml` | `default_contacts` → `allow_default_matrix: true`; `rat_flea_bite` and `compartmental_deposition` rows copy each type's `animal_bite` matrix | Bins must agree across modes. Uptake FOI reads the sidecar, not these contacts (`appendCompUptakeSources`) |
| `policies.yaml` | `freeze_traveller_when_sick` removed | Hops to `freeze_in_place` (non-temporary) and was suspected of the same divide-by-zero. Not confirmed |
| `policies.yaml` | temporal `reduce_leaving_town_once_bad` removed (`temporal_policies: []`) | `fair_attendance` sits past the 64-activity mask (cap raised on `fork/raise-policy-cap-128`) |
| `rats_plugin.yaml` | replaced by Rats `configs/sparse_run/run.yaml` (ode_params, round-down, **seasonality on**); input paths → JUNE2 `data/data_plague/` | The plugin now has 23 compartments; the old file had defaults only |
| `rats_plugin_sidecar.yaml` | `model_config_path` → this dir | Stale path |
| `init_config.yaml` + `data/data_plague/initial_state_sparse_seeded_23.h5` | new: `gen_initial_state rats_plugin.yaml --seed-node 415876` (RI 5, HII 0.5, FI 5) | The old `initial_state_sparse_seeded.h5` has 20 columns: `initial_state shape mismatch: expected [868335, 23]`. Node 415876 is at Weymouth (50.61, −2.45), the same node the old file seeded |

## JUNE2 bug: trip-end SIGFPE (source fix needed)

When a temporary hop's last slot gives no venue, `advanceHoppedSchedule` clears the hop. The policy branch of `assignHoppedSlot` still calls `findLastNonNullVenueOnHop`, which divides by zero. It is present on `slim-events-output`, `fork/main`, `fork/sticky_venues` and `fork/raise-policy-cap-128`. A `PolicyManager` always exists, so emptying the policies does not help. Triggers in month 1: `Fair_lodging` 790, `Fair_day_trip` 13; about 18,800 per full run. Switching the last fair slots to `residence` or disabling travellers did not avoid it. **No config-only workaround short of removing fairs.** Details: `june2_hop_end_guard.diff`. A mission statement for the fix was written for a separate session.

## Results

| | 1 month (seed 1348) | full 1348-06-01 → 1350-03-01, seed 1348 | full, seed 1349 |
|---|---|---|---|
| Wall time | 4 m 48 s | 1 h 38.7 m | 1 h 38.3 m |
| Peak RSS | 1.61 GB | 1.66 GB | 1.66 GB |
| `simulation_events.h5` | 23.7 MB | 66 MB | 74 MB |
| Rats `state.bin` | 1.46 GB (pre-allocated) | 2.56 GB | 2.56 GB |
| Infections (incl. 100 seeds) | 283 | 100,078 | 119,180 |
| of which animal_bite / respiratory / rat_flea_bite | 82 / 101 / 0 | 20,235 / 76,480 / 3,263 | 25,384 / 88,932 / 4,764 |
| Deaths | 203 | 89,800 (13.0 %) | 106,598 (15.5 %) |

- **Cost is about 4.7 min per simulated month, close to flat.** The rats ODE (868k nodes × 23 compartments, dt 0.2) dominates: the non-rat month took 45 s. Memory is flat at about 1.66 GB.
- **Takeoff: yes, at the initial values.** Seed 1349's human chain never died out. Seed 1348's did: weekly infections fell to 0 by week 7. It was reignited by the rat epizootic around week 11 (rat-to-human infections from month 3).
- **The epidemic is not over at `end_date`.** Monthly deaths peak in months 17–18 (about 1349-11/12) at 18–21k and are still 11k in the last month. This contradicts the #43 premise that most deaths are over by 1350-03-01, at these initial values.
- **Seed noise is large:** total deaths differ by 17 % between the two seeds, and the early phase differs qualitatively (die-out and rat reseeding vs. a continuous chain).
- `/lookups/population_networks` is still 21 MB per file.
- `state.bin` writes **two snapshots per interval** (t and t + 1/24 d), 184 in all. It outgrows its 104-snapshot pre-allocation to 2.56 GB per Trial with 4 compartments at weekly intervals. Its output directory is relative to the cwd and must already exist. Per-Trial runs need it pointed into the Trial dir or cut down.

## Outputs (local, not in git)

The run dirs, logs and `/usr/bin/time` output are in the session scratchpad, and `state.bin` files are in `JUNE2/results/rats_smoke*/`. Neither is kept: re-run to regenerate.

## External dependencies NCC must provide

- `libplague_rats_june_plugin.so`: build from Rats_cpp (`Simulation/cpp`) with `cmake -B build -DCMAKE_BUILD_TYPE=Release -DJUNE2_INCLUDE_DIR=<JUNE2>/include` and `cmake --build build --target plague_rats_june_plugin`. It must use the **same compiler and HDF5 as `disease_sim`** (here the `june2` conda env, with `HDF5_DIR`/`yaml-cpp_DIR` from it). Otherwise `dlopen` corrupts HDF5 state (Rats README).
- `rat_network_sparse.h5` (50 MB; identical to `Black_Death/Rat_network_builder/rat_network_sparse.h5`) and `initial_state_sparse_seeded_23.h5` (80 MB; regenerate with `gen_initial_state` from the same build, `--seed-node 415876`).
- The calendar CSVs `calendar_event_catchment_rules_with_markets.csv` and `calendar_events_with_markets.csv` (`MAY2/MAY/output/Medieval/`), referenced by absolute path.
- A JUNE2 build that includes the trip-end fix.

## Flags for later tickets

- **JUNE2 branch:** `fitted_3` needs `fork/sticky_venues` (`hop_schedule`, invitee-only slots) and `fork/raise-policy-cap-128` (64-activity mask). The Evaluator needs `slim-events-output`. This smoke run dropped those features: see [Pin JUNE2 fork branch or wait for upstream merge](https://github.com/gavdoubleu/june_fit/issues/36).
- **Day-0 shift premise:** the current rats config has seasonal terms on. #43 assumed it had none.
- **End date:** at these values the epidemic is far from over by 1350-03-01.
- **Seed noise:** two seeds give 17 % different deaths, plus early die-out in one. Repeats per point look necessary.
- **Rats `state.bin`:** 2.56 GB per Trial with doubled snapshots. It needs a smaller output or a per-Trial directory.
