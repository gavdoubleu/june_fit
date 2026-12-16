# Plague fit on Hamilton

Hamilton runs the Seed-offset Fit (see `../CONTEXT.md`, Seed offset; described in `../ncc/README.md`, Seed-offset fit) and the Anthroponotic Fit (see `../CONTEXT.md`, Anthroponotic fit; `../ncc/README.md`, Anthroponotic fit). NCC's copies are not started; each is a fresh Study here with its own Trial database.

`fit_seed_offset.yaml` is the Fit; `fit_seed_offset_check.yaml` is the same spec with one Trial (initial values, so `seed_offset` 0) and its own `trial_root`, used to check Render → Run → Evaluate → Cleanup end to end before the launch. Both differ from `../ncc/`'s files only in `run_vars`, `trial_root`, `execution` and the `run` line's `mpiexec`. Templates are the shared `../templates_seed_offset/`.

`fit_anthroponotic.yaml` is `fit_seed_offset.yaml` with `rat_to_human_transmissibility` and `human_to_rat_deposition` fixed at 0 as run_vars, the same templates and Evaluator. It differs from `../ncc/fit_anthroponotic.yaml` in the same four places, and in the upper bounds of `animal_bite_transmissibility` and `respiratory_transmissibility`: 1.0 each, not 0.15 and 0.3. It has no Hamilton check spec: NCC's check Trial (job 1226459) showed the epidemic takes off between people alone and nothing is infected through `rat_flea_bite`, and the Seed-offset Fit has run the Hamilton pipeline. Its first Trial is at the initial values (`seed_offset` 0), as that check was: once it is scored, check its `rat_flea_bite` infections are 0.

## Launch

From `projects/plague/hamilton/` on the login node, in tmux so the fitter outlives the session (it only submits and polls; Trials run under SLURM). Check first, then the Fit:

```bash
cd ~/Work/june_fit/projects/plague/hamilton
tmux new -d -s plague-seed-offset-check-43c "OMP_NUM_THREADS=1 PYTHONUNBUFFERED=1 ../../../.venv/bin/june-fit fit fit_seed_offset_check.yaml 2>&1 | tee ~/Work/plague_seed_offset_check_43c_fitter.log"
tmux new -d -s plague-seed-offset-43c "OMP_NUM_THREADS=1 PYTHONUNBUFFERED=1 ../../../.venv/bin/june-fit fit fit_seed_offset.yaml 2>&1 | tee ~/Work/plague_seed_offset_43c_fitter.log"
```

The Anthroponotic Fit, no check first:

```bash
tmux new -d -s plague-anthroponotic-43c "OMP_NUM_THREADS=1 PYTHONUNBUFFERED=1 ../../../.venv/bin/june-fit fit fit_anthroponotic.yaml 2>&1 | tee ~/Work/plague_anthroponotic_43c_fitter.log"
```

Re-running a launch command resumes the same Study.

`PYTHONUNBUFFERED=1` is what makes the log follow the Fit. Without it Python block-buffers stdout at 8 KiB, because `tee` is a pipe and not a terminal, and `june-fit` writes one short line per scored Trial: at about 30 Trials an hour the log reaches `tee` in 8 KiB bursts **roughly every 11 hours**, ending each time mid-line. Study 2 ran without it, which is why `plague_seed_offset_43c_study2_fitter.log` sat unchanged from 02:54 to past 13:30 on 16 Dec while its fitter was submitting Trials normally. A log that has stopped growing is not evidence that the fitter has stopped; `june-fit status` and `squeue` are. Anything still in the buffer is lost if the fitter is killed (Python does not flush on SIGTERM), but only the log lines: every loss is in the Trial database, which `status`, `best` and `landscape` read.

### Study 2 of each: widened bounds, 2000 Trials (15 Dec)

Study 1 of each Fit (Seed-offset 219 Trials, Anthroponotic 300) ran the spec kept in `fit_seed_offset_study1.yaml` / `fit_anthroponotic_study1.yaml`. Its best Trials sat on bounds, so the specs now have wider ones: `seed_offset` up to 250 (6 Feb 1349; was 150) and `respiratory_transmissibility` down to 1e-5 (was 3e-4) in both; in the Seed-offset Fit also `rat_to_human_transmissibility` up to 250 (was 15) and `human_to_rat_deposition` up to 500 (was 50), the Zoonotic Fit's. Plain `fit` refuses to resume Study 1. Each Study 2 was started once, seeded with all of Study 1's Trials:

```bash
tmux new -d -s plague-seed-offset-43c-s2 "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_seed_offset.yaml --new-study --seed-from fit_seed_offset_study1.yaml 2>&1 | tee ~/Work/plague_seed_offset_43c_study2_fitter.log"
tmux new -d -s plague-anthroponotic-43c-s2 "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_anthroponotic.yaml --new-study --seed-from fit_anthroponotic_study1.yaml 2>&1 | tee ~/Work/plague_anthroponotic_43c_study2_fitter.log"
```

After that, the plain launch commands resume Study 2. Don't repeat `--new-study`: it would start a Study 3. For exploration, `n_startup_trials` (seeds + 256: 475 and 556) has GPSampler draw each Study 2's first 256 Trials uniformly (log-uniform on log params) over the wider box before it models the losses.

### Stopped 16 Dec, with 64 Trials cancelled mid-flight

Both Study 2 fitters were stopped on 16 Dec at about 13:41 (SIGTERM to the two login1 processes, which ended their tmux sessions), after 22.4 h: Seed-offset 666 of 2000 Trials complete, best loss 111336 (Trial 811); Anthroponotic 690 of 2000, best 118067 (Trial 60, a Study 1 seed). No Trial had failed in either. The 64 Trials then in flight — 32 per Fit, all still `PENDING`, none running — were `scancel`led by hand.

**Those 64 Trials are still recorded `submitted`, and resuming needs `circuit_breaker` raised first.** `status` will keep showing `submitted 32` per Fit, and its heartbeat line will keep naming the dead fitter, until a new fitter collects them. When one does, each cancelled job is a `cancelled` poll that `trial_frame.classify` maps to an **infrastructure failure** (cancelled by someone other than `june-fit`: "nothing to do with the params"). Two consequences, both from the defaults, as neither `max_retries` nor `circuit_breaker` is set in the specs:

- `fit_loop.handle_end` counts *every* non-complete Trial towards `failures_in_a_row`, infrastructure failures included, so the default `circuit_breaker: 3` **trips on the third collected Trial** and stops submission. Resuming as-is would stop almost at once, over and over, until all 64 had been worked through a few at a time.
- Each is then retried as a fresh Trial with the same params (`policy.retry_due` retries infrastructure failures up to the default `max_retries: 2`), so no parameter point is lost.

So before the next resume, set `circuit_breaker` in both specs high enough to absorb the 64 (say 70), run `fit` once to let it collect and retry them, then put it back to 3 — leaving it high would hide a genuine run of failures. Both `circuit_breaker` and `max_retries` are outside `spec_hash` (it covers params, bounds, scale, type, templates, `render_glob`, `run`, `run_vars`, `seed`, `seed_policy`), so changing them does not refuse the resume or start a new Study.

## Watch

The same commands with `fit_anthroponotic.yaml` (and its own log and landscape file) for the Anthroponotic Fit.

```bash
../../../.venv/bin/june-fit status fit_seed_offset.yaml
../../../.venv/bin/june-fit best fit_seed_offset.yaml
../../../.venv/bin/june-fit landscape fit_seed_offset.yaml --out ~/Work/plague_seed_offset_landscape.html
squeue -u $USER
tail -f ~/Work/plague_seed_offset_43c_study2_fitter.log
```

`status` is the honest answer to "is it still going?"; `tail -f` only is if the fitter was launched with `PYTHONUNBUFFERED=1` (see Launch).

## Toolchain

The `june2` micromamba env, `/nobackup/klcn31/micromamba/envs/june2`: its `c++`/`mpicxx`, OpenMPI 5.0.11, HDF5 2.2.0, yaml-cpp 0.8. `disease_sim` and the Rats plugin are both built with it, and `run` calls its `mpiexec` by absolute path, never `/apps/bin/mpiexec` or a module. Python: `uv sync` in `~/Work/june_fit` (uv in `~/.local/bin`) gives `.venv`, the Evaluator's interpreter. The plague tests need pandas on top: `../README.md`, Validate.

## Pins and build record

- JUNE2: `~/Work/JUNE/JUNE2/build/disease_sim`, `51520aa` (the commit NCC's `build-noprof/` runs), `-DENABLE_PROFILING=OFF`, built 14 Dec. Not pinned: Trials run whatever this build holds.
- Rats: `e0487ee` (master), `-DPLAGUE_RATS_MPI=ON -DJUNE2_INCLUDE_DIR=~/Work/JUNE/JUNE2/include`, built 14 Dec on a `shared` compute node into `~/Work/Rats/Rats/Simulation/cpp/build-mpi/`. `libplague_rats_june_plugin.so` sha256 `4ac992e23d8de26884778a896099611f8c6ece3d1fb812bc0c24896abd7cb4ae`. RPATH is the `june2` env's `lib`; `ldd` shows the same `libhdf5(_cpp).so.320`, `libyaml-cpp.so.0.8`, `libmpi.so.40` and `libstdc++` as `disease_sim`. All plugin test suites pass, `test_plugin_mpi` at 1, 2 and 4 ranks; script and log in `build-mpi/build_and_tests.{sh,log}`. The earlier `86135d4` build is kept in `build-mpi-86135d4-stale/`.
- Rats pin matches NCC: NCC's `build-mpi/` was rebuilt from `e0487ee` for the Zoonotic Fit, and every NCC plague Fit's pin comment names it (`c1fc0c4`).
- `HDF5-DIAG ... object 'latitudes' doesn't exist` lines in the logs are the plugin probing for an optional dataset; harmless.

## Inputs (checked 2026-12-14)

| File | sha256 |
|---|---|
| World `~/Work/MAY/MAY/output/Medieval_lay_subsidies/world_state_medieval_with_fairs_full.h5` | `77d6ad233bc235ff7ecf9405119f18f09befc0779f498476248c4b07088ce2e2` |
| `calendar_events.csv` (beside the world) | `5b1aad35c241fec4b263a69d42057052d7ed24f62a509ac6bf9cb9fe03671229` |
| `calendar_event_catchment_rules.csv` (beside the world) | `84b5e4aabb66fdd97834e3110a9294c10016f87ffffee253d0501c631237f095` |
| `~/Work/JUNE/JUNE2/data/data_plague/rat_network_sparse_lay_subsidies.h5` | `01032a61…3906326` ✓ |
| `…/initial_state_sparse_lay_subsidies_plague_free.h5` (copied from NCC) | `897616a3…be83ac3` ✓ |
| `…/initial_state_sparse_lay_subsidies_seasonal.h5` (copied from NCC) | `c8de3831…a381c61ef` ✓ |

✓: matches `../data/rat-network/README.md`.

## Storage

Trial roots are on Lustre: `/nobackup/klcn31/plague_fit/trials_seed_offset_43c`, `/nobackup/klcn31/plague_fit_check/trials_seed_offset_43c` and `/nobackup/klcn31/plague_fit/trials_anthroponotic_43c`. The roots without `_43c` hold the superseded Studies, which lost five counties (see `plans/plague-hamilton-seed-offset.md`) (`/home` is NFS).

## SLURM

Partition `shared`, one node, 8 tasks × 1 CPU, 32G, 2 h 10 min per Trial (about twice the check Trial's wall time); 32 Trials at once for each Fit (Seed-offset Study 1: 16), 512 cores in all. `execution` is outside the spec hash, so `max_concurrent` and `time` can change mid-Study.

Check Trial (2026-12-14, job 19745552 on cn043, initial values so `seed_offset` 0): Render → Run → Evaluate → Cleanup all exited 0, loss 258922. The 200 seeded people were infected on day 0 and the epidemic took off: 2.59M ever infected and 2.00M deaths of 3.37M (morbidity 0.77, mortality 0.59), peaking at 217k active infections. Wall time was 65 min for 638 days, about 6 s/day; the pace barely changed between the seed and the peak. Each rank used about 2.1 GB, and the job's MaxRSS was 21 GB of the 32G. `run/` reached 1.3 GB by day 188; Cleanup left 17 MB.

Probe (2026-12-14, job 19745304, `/nobackup/klcn31/plague_fit_probe/probe.sh`): with these flags and no `-A`/`--qos`, the env's `mpiexec -n 8` started inside the one-node allocation and bound each rank to its own core. The `shared` QoS caps a user at 5077 CPUs, far above 16 × 8. Partition MaxTime is 3 days.

The fitter runs in tmux on the login node. The login node puts no cgroup CPU or memory cap on user processes; the only limit is 7 days of CPU time per process, and the fitter spends almost all of its time idle between polls. The 96 h Fit is longer than `shared`'s 3-day MaxTime, so the fitter could not run as a single SLURM job anyway. The login node is "at risk" 8–10am on Tuesdays: if the fitter dies, re-run the launch command. The SLURM jobs keep running, and the restarted fitter collects them.
