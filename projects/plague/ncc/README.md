# Plague fit on NCC

`fit.yaml` is the main fit; `fit_check.yaml` is the same spec with one Trial (profiling build, own `trial_root`), used to check Render → Run → Evaluate → Cleanup end to end before a launch. Build and data pins: `../smoke/ncc/README.md`.

## Launch

From the login node, in tmux so the fitter outlives the session (it only submits and polls; Trials run under SLURM):

```bash
cd ~/Work/JUNE2/june_fit/june_fit/projects/plague/ncc
tmux new -d -s plague-fit "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit.yaml 2>&1 | tee ~/Work/plague_fit_fitter.log"
```

For the check, swap `fit_check.yaml`, session `plague-fit-check` and log `~/Work/plague_fit_check_fitter.log`.

## Watch

```bash
../../../.venv/bin/june-fit status fit.yaml
../../../.venv/bin/june-fit best fit.yaml
../../../.venv/bin/june-fit landscape fit.yaml --out ~/Work/plague_landscape.html   # loss landscape plots
squeue -u $USER
tail -f ~/Work/plague_fit_fitter.log
```

Re-running the launch command resumes the same Study.

## Study 2: widened bounds, seeded from Study 1

Study 1 (14 Dec, 300 Trials) ran the spec kept in `fit_study1.yaml`. `fit.yaml` has wider bounds since, so plain `fit` refuses to resume. Study 2 was started once with:

```bash
tmux new -d -s plague-fit "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit.yaml --new-study --seed-from fit_study1.yaml 2>&1 | tee ~/Work/plague_fit_study2_fitter.log"
```

After that, the plain launch command resumes Study 2. Don't repeat `--new-study`: it would start a Study 3.

## Zoonotic fit

`fit_zoonotic.yaml` is a separate Fit (see `../CONTEXT.md`, Zoonotic fit): `fit.yaml` with `animal_bite_transmissibility` and `respiratory_transmissibility` fixed at 0 as run_vars, so only `rat_to_human_transmissibility` and `human_to_rat_deposition` are fitted. Its own Trial database (`~/Work/plague_fit/trials_zoonotic`); nothing it does touches `fit.yaml`'s. Same Evaluator, so losses compare directly with `fit.yaml`'s. `fit_zoonotic_check.yaml` is the same spec with one Trial and its own `trial_root`.

Check first, then the fit, each in its own tmux session and log:

```bash
tmux new -d -s plague-zoonotic-check "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_zoonotic_check.yaml 2>&1 | tee ~/Work/plague_zoonotic_check_fitter.log"
tmux new -d -s plague-zoonotic "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_zoonotic.yaml 2>&1 | tee ~/Work/plague_zoonotic_fitter.log"
```

Watch with `status`/`best fit_zoonotic.yaml`: commands on bare `fit.yaml` show the other Fit.

## Seed-offset fit

`fit_seed_offset.yaml` is a separate Fit (see `../CONTEXT.md`, Seed offset): `fit.yaml`'s four Fit parameters plus `seed_offset`, the day (0-150 after 1348-06-01) on which 200 exposed people are seeded at Weymouth (`S006617`). The rats start plague-free (`initial_state_sparse_lay_subsidies_plague_free.h5`, see `../data/rat-network/README.md`) and are infected only by people. The run still starts on 1348-06-01 and ends on 1350-03-01. The Evaluator has no Day-0 shift (`--shift-min 0 --shift-max 0`) and scores up to 1350-02-28, so its losses don't compare directly with `fit.yaml`'s.

Its templates are `../templates_seed_offset/`: symlinks to `../templates/`, except `bulk_seeds_plague.csv`, which is rendered. A change to a shared template changes both Fits' spec hashes. Its own Trial database (`~/Work/plague_fit/trials_seed_offset`). `fit_seed_offset_check.yaml` is the same spec with one Trial (seed_offset 0) and its own `trial_root`: it checks that a seed on the run's first day fires and that the epidemic takes off from people alone.

Check first, then the fit, each in its own tmux session and log. max_concurrent is 32: if Study 2 of `fit.yaml` is still running, lower it to 16 until that finishes.

```bash
tmux new -d -s plague-seed-offset-check "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_seed_offset_check.yaml 2>&1 | tee ~/Work/plague_seed_offset_check_fitter.log"
tmux new -d -s plague-seed-offset "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_seed_offset.yaml 2>&1 | tee ~/Work/plague_seed_offset_fitter.log"
```

Watch with `status`/`best fit_seed_offset.yaml`.
