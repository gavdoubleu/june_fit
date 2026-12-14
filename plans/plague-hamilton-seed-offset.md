# Plan: run the Seed-offset plague Fit on Hamilton

> Grilling session 2026-12-14. Terms: `projects/plague/CONTEXT.md`. Model for every file: `projects/plague/ncc/`.

## Decisions

- **Fit**: the Seed-offset Fit only (`seed_offset` fitted, 200 exposed at Weymouth `S006617`, rats plague-free on
  the seasonal state). Not the Zoonotic Fit.
- **Hamilton only**: this is where the Seed-offset Fit runs; NCC's copy is not started. A fresh Study in its own
  Trial database here, not seeded from NCC.
- **Folder**: `projects/plague/hamilton/`, mirroring `ncc/`: `fit_seed_offset.yaml`, `fit_seed_offset_check.yaml`,
  `README.md`. Templates stay shared: `../templates_seed_offset` (no machine paths in it, so untouched).
  Only `run_vars`, `trial_root`, `execution` and the `run` line's `mpiexec` differ from NCC.
- **Toolchain**: the `june2` micromamba env (`/nobackup/klcn31/micromamba/envs/june2`: its `c++`, `mpicxx`,
  OpenMPI 5.0.11, HDF5, yaml-cpp). `disease_sim` is already built with it; Rats is built with it too, and `run`
  calls that env's `mpiexec` by absolute path, never `/apps/bin/mpiexec` or a module.
- **JUNE2**: `~/Work/JUNE/JUNE2/build/disease_sim`, `51520aa`, `ENABLE_PROFILING=OFF`: the same commit NCC's
  `build-noprof/` runs. Not rebuilt.
- **Rats**: latest master, `e0487ee` (checked out 2026-12-14), built with `-DPLAGUE_RATS_MPI=ON`: the same
  commit NCC's `build-mpi/` was rebuilt from for the Zoonotic Fit (`c1fc0c4`).
- **Rat states**: copied from NCC (by the user), not regenerated; sha256s checked against
  `projects/plague/data/rat-network/README.md` (plague-free `897616a3…`, seasonal `c8de3831…`).
- **Trial roots**: `/nobackup/klcn31/plague_fit/trials_seed_offset` and
  `/nobackup/klcn31/plague_fit_check/trials_seed_offset` (Lustre; `/home` is NFS).
- **SLURM**: partition `shared`, `nodes: 1`, `ntasks: 8`, `cpus_per_task: 1`, `mem: 32G`, `time: 02:00:00`
  (revisit after the check Trial), `max_concurrent: 16`. `execution` is outside the spec hash, so
  `max_concurrent` and `time` can change mid-Study.
- **Everything else as NCC**: params and bounds, seed 1348, `per_trial`, Evaluator and Cleanup flags,
  GPSampler, 300 Trials, `max_hours: 96`.

## Already on Hamilton (checked 2026-12-14)

| Item | Path | State |
|---|---|---|
| World | `~/Work/MAY/MAY/output/Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` | sha256 `77d6ad23…e2e2` ✓ |
| Calendar CSVs | beside the world | present; sha256 to check |
| Rat graph | `~/Work/JUNE/JUNE2/data/data_plague/rat_network_sparse_lay_subsidies.h5` | present; sha256 to check |
| Domain decomposition | `~/Work/JUNE/JUNE2/data/domain_decomposition/plague` | present |
| `disease_sim` | `~/Work/JUNE/JUNE2/build/disease_sim` | `51520aa`, built 14 Dec |
| Rats source | `~/Work/Rats/Rats` | `e0487ee`; `build-mpi/` is a stale `86135d4` build |
| june_fit | `~/Work/june_fit`, branch `plague` | up to date; no `.venv`, no `uv` |

## Phases

1. **Build Rats.** On a compute node (`srun -p shared -n 1 -c 8`): fresh `build-mpi/` at `e0487ee` with the `june2`
   compilers and `-DPLAGUE_RATS_MPI=ON -DJUNE2_INCLUDE_DIR=~/Work/JUNE/JUNE2/include`; build the plugin and its
   tests; run the tests, including `test_plugin_mpi` under the env's `mpiexec`. Check with `ldd` that the `.so` and
   `disease_sim` link the same HDF5/yaml-cpp/MPI. Record the `.so` sha256.
2. **Inputs.** User copies `initial_state_sparse_lay_subsidies_{plague_free,seasonal}.h5` from NCC into
   `~/Work/JUNE/JUNE2/data/data_plague/`. Check the sha256s of those, the rat graph and the calendar CSVs.
3. **Python env.** Install `uv` to `~/.local/bin`; create `~/Work/june_fit/.venv` with june_fit editable plus
   numpy, scipy, h5py, pyyaml. Run `pytest projects/plague/tests` and the core tests.
4. **Configs.** Write `hamilton/fit_seed_offset.yaml`, `fit_seed_offset_check.yaml` (1 Trial, own name and root)
   and `README.md` (launch, watch, build record, pins). `june-fit validate` both. Add Hamilton to
   `projects/plague/README.md`.
5. **SLURM probe.** A 5-minute job on `shared` with the same flags running `mpiexec -n 8` of a trivial program:
   checks that OpenMPI 5 starts inside a one-node SLURM allocation, binds 8 ranks, and needs no `-A`/`--qos`
   (`sacctmgr` shows no account for this user). Also check that a long-lived tmux fitter is allowed on the login
   node; if not, run the fitter itself as a long SLURM job.
6. **Check Trial.** `fit_seed_offset_check.yaml` in tmux: Render → Run → Evaluate → Cleanup end to end, seed
   on day 0, epidemic takes off. Record wall time, s/day, peak RSS and disk in the README; set `time` to about
   twice the wall time.
7. **Launch.** `fit_seed_offset.yaml` in tmux session `plague-seed-offset`, log
   `~/Work/plague_seed_offset_fitter.log`. Watch the first ~16 Trials (failures, s/day, Lustre load).

## Open

- ~~Does Hamilton's `shared` QoS cap jobs or cores per user below 16 × 8?~~ No: 5077 CPUs per user (phase 5).
- NCC's README calls the Seed-offset Fit NCC's; once Hamilton runs it, say so in `ncc/README.md`.

## Missing counties (found 2026-12-14)

Every plague Fit so far, on NCC and Hamilton, simulated 3,367,228 of the Medieval world's 3,570,780 people. JUNE2's
`data/domain_decomposition/plague/` files named the ridings `YORKSHIRE, EAST RIDING` (and so on) where the world has
`YORKSHIRE ER/NR/WR`, and left out `LONDON` and `HAMPSHIRE IOW`. The partitioner gave counties missing from the
centroids file to no rank, and only warned about it on stderr. 267 of 4,878 Priest deaths lie in those counties, so
they scored at the Background floor. No Court rolls lie in them.

- Both Hamilton Studies were stopped on 2026-12-14. Their trial roots (`/nobackup/klcn31/plague_fit/trials_seed_offset`,
  `trials_anthroponotic`) stay as a "before" baseline and are **superseded**. So are all earlier NCC Fit results,
  including Trial 192's replay. Don't use them for parameter estimates.
- JUNE2 branch `partition-missing-units-error`: the files are fixed (all 43 counties, the world's names). The
  top-level duplicates in `data/domain_decomposition/` are deleted. The partitioner now throws if any world unit at
  the partition level is missing from the centroids file.
- Restart: run the check Trial (`Total units partitioned: 43`, a population of 3,570,780, no partitioner warning) and
  set `time` from it again. Then start both Fits as fresh Studies with new trial roots and Study names; don't resume
  the old journals.
