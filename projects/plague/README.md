# Plague fit: lay-subsidies world

Fits four transmission params of JUNE2 + rats plugin to Priest deaths and Court rolls, 1348-06-01 → Data cut-off 1350-01-30. Terms: [CONTEXT.md](CONTEXT.md). Requirements: [project PRD](docs/project-prd.md), [cost-method PRD](docs/cost-method-prd.md).

## Files

| Path | What |
|---|---|
| `fit.yaml` | Fit spec: params, machine paths (`run_vars`), run and evaluate commands. Moving machine: edit `run_vars` only |
| `templates/` | JUNE2 + rats configs, rendered per Trial |
| `ncc/` | NCC Fit specs and launch steps: the main Fit (Studies 1–2) and the Zoonotic Fit |
| `hamilton/` | Hamilton Fit specs and launch steps: the Seed-offset and Anthroponotic Fits, with their build record and input sha256s |
| `evaluate.py` | Evaluator. Single file on purpose: Evaluator id hashes command + this file |
| `cleanup.py` | Cleanup: writes `run/trial_summary.h5`, deletes `run/simulation_events.h5` (not in the Evaluator id) |
| `data/*-targets.csv`, `target-regions.csv` | Targets, matched to the world by `match_targets.py` |
| `data/court-roll-windows.csv` | World-free Court roll windows, from `build_court_roll_windows.py` |
| `data/lag-kernel-parameters.json` | Priest-death lag kernels, from `derive_lag_kernels.py` |
| `data/raw/` | In-project source copies; provenance in `raw/README.md` |
| `data/rat-network/` | Rat graph/initial-state record and sha256s |
| `docs/` | PRDs and cost method |
| `smoke/` | Smoke-run records; `full_world/` is current, rest stale |
| `tests/` | Evaluator, Cleanup, kernel and Target-preparation tests |
| `trials/` | Trial root (gitignored) |

## Regenerate Targets

From `data/`, in order; each writes beside itself:

```bash
cd data
R="uv run --no-project --with pandas,h5py,scipy python"
$R build_court_roll_windows.py      # court-roll-windows.csv
$R derive_lag_kernels.py            # lag-kernel-parameters.json
$R match_targets.py <world.h5>      # *-targets.csv, target-regions.csv
```

New world: rerun `match_targets.py` only. Changed kernels: copy new values into `fit.yaml` `evaluate` flags.

## Validate

```bash
june-fit validate fit.yaml
uv run --no-project --with pandas,h5py,scipy,pyyaml,pytest --with-editable ../.. pytest tests   # from projects/plague
```

## Launch

```bash
june-fit fit fit.yaml
```

`execution` and `minimiser` are local placeholders owned by the NCC ticket (#66).

## Find best Trial

```bash
june-fit status fit.yaml      # progress, top Trials
june-fit best fit.yaml        # best Trial number, loss, params
june-fit apply-best fit.yaml --out <dir>   # configs at best params
```

Trial outputs: `trials/trial-NNNN/run/`.

## Cleanup and Rescore

`fit.yaml`'s `cleanup:` runs `cleanup.py` after a Trial is scored. It builds the Evaluator input from `run/simulation_events.h5`, writes the Trial summary to `run/trial_summary.h5.tmp`, rereads and checks it, renames it to `run/trial_summary.h5`, then deletes the events file. Everything else in `run/` stays (`configs/`, JUNE2's `manifest.yaml` and `cpu_profile.prof`, ~3 MB). Failed Trials are not cleaned up.

- Trial summary: Evaluator input (start date, population, ever-infected count, each death's time and home Region) + total deaths, Overall mortality and morbidity rates, `format_version`. HDF5, gzip. No Fit parameters or seed.
- `evaluate.py` reads the events file if present, else the summary, else fails. It refuses a summary `format_version` other than its own.
- Killed Cleanup: leaves the events file (maybe with a stray `.tmp`), or the events file plus a complete summary. Run it again by hand to finish: `python cleanup.py --trial-dir trials/trial-NNNN`.
- Rescore (`june-fit rescore`) scores from the summary. Works for any change to scoring flags (Tenant fraction, Shares, kernels, Court roll windows), not for an Evaluator that needs more than the Evaluator input.

Checked 2026-12-13 on NCC: copy of the month-1 run (`~/Work/plague_ncc_smoke/month1_seed1348`, 809 deaths): scored, cleaned up, rescored. Result JSON identical; events 120 MB → summary 18 KB; Cleanup 2 s, 0.14 GB.

## Pins

- JUNE2: `sticky-venues-port` `a5fe82d`.
- Rats plugin: `a6aa897` + local `stepper.cpp` edit (zero states below 1e-30), built against the same HDF5 and yaml-cpp as `disease_sim` ([smoke record](smoke/full_world/README.md)).

## External inputs (per machine)

- [ ] World `Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5`, 13 Dec build, sha256 `77d6ad23…2ce2e2` (full value in `fit.yaml`).
- [ ] Calendar CSVs: `calendar_events.csv`, `calendar_event_catchment_rules.csv` beside the world.
- [ ] Rat graph + initial state pair, sha256s in [rat-network README](data/rat-network/README.md).
- [ ] JUNE2 `disease_sim` build at pin, and its domain-decomposition dir.
- [ ] Rats plugin `.so` at pin, linked against `disease_sim`'s HDF5.
- [ ] Python env for `evaluate.py`: numpy, scipy, h5py, pyyaml, june_fit.

## Per-Trial cost (laptop numbers, pending NCC ticket #66)

From the full-window smoke runs, two sharing a 14-core laptop, `OMP_NUM_THREADS=7` each:

- ~3.7 h wall (3 h 47 m, 3 h 39 m).
- 8.0 GB peak RSS.
- Disk: ~1.2 GB events while the Trial runs. The 2.1 GB rats `state.bin` is no longer written (`compartments: []`).
- After Cleanup: ~15 MB per Trial, estimated. The summary costs 7.7 bytes per death on the Evaluator fixture (cut from a full-window run: 61,371 deaths, 470 KB); a full window has ~1.7 M deaths (47–48 % of 3.57 M) → ~13 MB, plus ~3 MB JUNE2 leftovers in `run/`. Not yet measured on a whole full-window run.
- Evaluation: ~5.5 s, 0.3 GB.

## Hand run of Evaluator (2026-12-13)

`fit.yaml` evaluate flags on `data/plague_full_smoke/full_seed{1348,1349}` (gitignored). Caveat: those runs used the 12 Dec world and a calendar without 11 unhosted `Fair_lodging` events ([smoke record](smoke/full_world/README.md)).

| | seed 1348 | seed 1349 |
|---|---|---|
| loss | 157,291 | 167,487 |
| Priest deaths: deviance / weighted | 71,663 / 37,956 | 68,824 / 36,452 |
| Court rolls: deviance / weighted | 13,265 / 119,336 | 14,565 / 131,035 |
| mortality / morbidity rate deviance (share 0) | 0.025 / 3.35 | 0.116 / 4.12 |
| Day-0 shift (range −30…120) | 10 d | 104 d |
| Priest-death Regions without simulated deaths | 30 / 3,455 | 30 / 3,455 |
| Priest deaths at floor | 437 / 4,875 | 607 / 4,875 |
| Tenant fraction 0.2: Court-roll deaths implied / recorded | 2,488 / 2,419 (1.03) | 2,509 / 2,419 (1.04) |
| Court rolls scored (dropped before start / after cut-off) | 287 (15 / 25) | 287 (15 / 25) |
| simulated mortality / morbidity | 48.4 % / 51.7 % | 46.6 % / 49.7 % |
| wall / peak RSS | 5.4 s / 0.27 GB | 5.5 s / 0.29 GB |

- Tenant fraction 0.2 implies 3–4 % more Court-roll deaths than recorded (0.18 gave 7 % fewer); shift unchanged by the switch.
- Day-0 shift differs by 94 d between seeds; loss-by-shift is rugged (many local minima). Seed noise in shift is large next to its role in the loss.
- Court rolls dominate the loss (~3× Priest deaths' weighted contribution).

## Decisions

- Cost method: [docs/cost-method.md](docs/cost-method.md)
- Court roll windows: [data/court-roll-windows.md](data/court-roll-windows.md), [data/court-roll-feasibility.md](data/court-roll-feasibility.md)
- Tenant fraction: [data/tenant-fraction.md](data/tenant-fraction.md)
- Rat seasonality: [data/rat-seasonality.md](data/rat-seasonality.md)
- Fair lodging fallback: [data/fair-lodging-fallback.md](data/fair-lodging-fallback.md)
