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

`fit_zoonotic.yaml` is a separate Fit (see `../CONTEXT.md`, Zoonotic fit): `fit.yaml` with `animal_bite_transmissibility` and `respiratory_transmissibility` fixed at 0 as run_vars, so humans catch plague only from rat fleas. It fits `rat_to_human_transmissibility`, `human_to_rat_deposition` and `rat_seed_day`. There is no human seed: plague enters through a Rat seed on day `rat_seed_day` (0–200 after 1348-06-01) at Weymouth node 360638 and its 3 nearest graph neighbours (10 infected rats, 1 hosted and 10 free infectious fleas at each; `../data/rat-network/README.md`, Zoonotic Rat seed). The rats start on the seasonal disease-free state (`initial_state_sparse_lay_subsidies_seasonal.h5`). It uses the Seed-offset Fit's Evaluator (no Day-0 shift, scored up to 1350-02-28), so its losses compare directly with that Fit's, not with `fit.yaml`'s. It needs the Rats MPI plugin from `e0487ee` or later (the `rat_seed:` block).

Its templates are `../templates_zoonotic/`: symlinks to `../templates/`, except `rats_plugin.yaml` (with the `rat_seed:` block) and `infection_seeds.yaml` (no `bulk_csv`, so no human seed). Its own Trial database (`~/Work/plague_fit/trials_zoonotic_43`; see below for the older `trials_zoonotic`); nothing it does touches `fit.yaml`'s. `fit_zoonotic_check.yaml` is the same spec with one Trial (`rat_seed_day` 0) and its own `trial_root`. That root holds a Trial of the earlier spec (seeded rats, Day-0 shift), so the check needs `--new-study`.

Check first, then the fit, each in its own tmux session and log:

```bash
tmux new -d -s plague-zoonotic-check "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_zoonotic_check.yaml --new-study 2>&1 | tee ~/Work/plague_zoonotic_check_fitter.log"
tmux new -d -s plague-zoonotic "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_zoonotic.yaml 2>&1 | tee ~/Work/plague_zoonotic_43_fitter.log"
```

That plain command now resumes Study `plague_zoonotic-2` (see below), whose log is `~/Work/plague_zoonotic_43_study2_fitter.log`. Add `PYTHONUNBUFFERED=1` after `OMP_NUM_THREADS=1` so the log keeps up with the Fit (`../hamilton/README.md`, Launch).

Watch with `status`/`best fit_zoonotic.yaml`: commands on bare `fit.yaml` show the other Fit.

### Another 1,000 Trials (15 Dec)

The Study's first 300 Trials finished on 14 Dec. `n_trials` was raised to 1,300 and the sampler is `TPESampler` with `multivariate: true`, in place of `GPSampler`: a GP refit costs O(n^3) in Trials, so 1,300 points would make every ask slow, and TPE spreads its draws more widely. Neither `n_trials` nor the sampler is in the spec hash, so the plain launch command resumed the same Study with the 300 Trials as the sampler's history — no `--new-study`, no re-run. It reached 1,175 complete Trials before the Evaluator change below stopped it.

Bounds were unchanged. `human_to_rat_deposition` sat on its 500 upper bound in 9 of the top 20 Trials of the first 300 (old Evaluator), but those 20 span 62–500, so the loss looks flat up there rather than cut off; if the extra Trials pin the bound more sharply, raising it needs a new Study seeded from this one.

### Study `plague_zoonotic-2`: rescored seeds, 1,000 more Trials (16 Dec)

Upstream commit `f7192b0` changed the Court-roll scoring on every live spec: `--tenant-fraction` 0.2 → 1/13, and `--excluded-counties KENT,DURHAM,HEREFORDSHIRE,CHESHIRE`. That gives a new Evaluator id (`3f2acbcfc7db8a5a`; the old one is `99d24de8f4a9ecd5`), so Study 1's losses no longer match what new Trials would score. The Fit was stopped (its 32 running jobs cancelled), and `june-fit rescore fit_zoonotic.yaml` rescored all 1,175 complete Trials under the new Evaluator. It used `rescore_execution`: 1 task, 1G, 10 min a job, as one evaluation takes ~11 s and ~114 MB.

The 32 cancelled Trials were then collected by a plain `fit` with `n_trials` briefly set to 1,175, so nothing new was submitted. They are recorded as Infrastructure failures, as `--new-study` is refused while any Trial is still running. The new Study was started on 16 Dec, 17:31, with `TPESampler` (`multivariate: true`) and `n_trials: 1000`, which counts only this Study's own Trials:

```bash
tmux new -d -s plague-zoonotic-s2 "OMP_NUM_THREADS=1 PYTHONUNBUFFERED=1 ../../../.venv/bin/june-fit fit fit_zoonotic.yaml --new-study 2>&1 | tee ~/Work/plague_zoonotic_43_study2_fitter.log"
```

It was seeded with the 1,175 rescored Trials (`seeded 1175 Trial(s) scored by evaluator 3f2acbcfc7db8a5a`). Bounds are unchanged, so no `--seed-from` was needed. Don't repeat `--new-study`: it would start a third Study. The plain launch command resumes this one.

### Zoonotic Studies 1–2: a world missing five counties, superseded

Study 1 (14 Dec, 94 Trials) ran the spec kept in `fit_zoonotic_study1.yaml`. Its best Trials sat on three upper bounds, so `fit_zoonotic.yaml` now has `rat_to_human_transmissibility` up to 250 (was 150), `human_to_rat_deposition` up to 500 (was 50) and `rat_seed_day` up to 200, 18 December 1348 (was 150). Study 2 was started with `--new-study --seed-from fit_zoonotic_study1.yaml` and stopped after about 128 Trials.

Both ran JUNE2 `51520aa`, whose partitioner silently dropped every county missing from the decomposition files: the three Yorkshire ridings, London and the Isle of Wight, 203,552 of the world's 3,570,780 people. JUNE2 `0072654` fixes the files and makes the partitioner throw on a missing unit. Their Trials stay in `~/Work/plague_fit/trials_zoonotic` for reference; don't seed from them.

The spec hash doesn't cover the JUNE2 build, so `--new-study` in that root would have seeded the new Study with the old Trials. The Fit therefore moved to the empty `trials_zoonotic_43` and was started on 14 Dec, 21:40, with the plain launch command above, without `--seed-from`. Its first Trial's `job.out` reports 43 Countys and 3,570,780 people. The plain command resumes it.

## Seed-offset fit

`fit_seed_offset.yaml` is a separate Fit (see `../CONTEXT.md`, Seed offset): `fit.yaml`'s four Fit parameters plus `seed_offset`, the day (0-150 after 1348-06-01) on which 200 exposed people are seeded at Weymouth (`S006617`). The rats start plague-free (`initial_state_sparse_lay_subsidies_plague_free.h5`, see `../data/rat-network/README.md`) and are infected only by people. The run still starts on 1348-06-01 and ends on 1350-03-01. The Evaluator has no Day-0 shift (`--shift-min 0 --shift-max 0`) and scores up to 1350-02-28, so its losses don't compare directly with `fit.yaml`'s.

Its templates are `../templates_seed_offset/`: symlinks to `../templates/`, except `bulk_seeds_plague.csv`, which is rendered. A change to a shared template changes both Fits' spec hashes. Its own Trial database (`~/Work/plague_fit/trials_seed_offset`). `fit_seed_offset_check.yaml` is the same spec with one Trial (seed_offset 0) and its own `trial_root`: it checks that a seed on the run's first day fires and that the epidemic takes off from people alone.

Check first, then the fit, each in its own tmux session and log. max_concurrent is 32: if Study 2 of `fit.yaml` is still running, lower it to 16 until that finishes.

```bash
tmux new -d -s plague-seed-offset-check "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_seed_offset_check.yaml 2>&1 | tee ~/Work/plague_seed_offset_check_fitter.log"
tmux new -d -s plague-seed-offset "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_seed_offset.yaml 2>&1 | tee ~/Work/plague_seed_offset_fitter.log"
```

Watch with `status`/`best fit_seed_offset.yaml`.

## Anthroponotic fit

Not started on NCC: it runs on Hamilton instead (`../hamilton/README.md`). The spec and check stay here as the NCC record; the check Trial ran here.

`fit_anthroponotic.yaml` is a separate Fit (see `../CONTEXT.md`, Anthroponotic fit): `fit_seed_offset.yaml` with `rat_to_human_transmissibility` and `human_to_rat_deposition` fixed at 0 as run_vars, so plague spreads only between people (respiratory and human-ectoparasite, `animal_bite`). It fits `animal_bite_transmissibility`, `respiratory_transmissibility` and `seed_offset`, at the Seed-offset Fit's bounds and initial values. The rats plugin still runs (about 5% of a Trial), so the model is the Seed-offset Fit's with two numbers set to zero. It uses the Seed-offset Fit's templates (`../templates_seed_offset/`, unchanged) and Evaluator, so its losses compare directly with the Seed-offset and Zoonotic Fits'. Its own Trial database (`~/Work/plague_fit/trials_anthroponotic`).

`fit_anthroponotic_check.yaml` is the same spec with one Trial (seed_offset 0) and its own `trial_root`. It checks that the epidemic takes off between people alone at the initial values. If it dies out, raise the initial values and upper bounds before the fit, as for the Zoonotic fit. It also checks that zero coupling means zero: the rats stay plague-free and nobody is infected through `rat_flea_bite`.

Check first, then the fit, each in its own tmux session and log. max_concurrent is 32, beside the Zoonotic fit's 32: SLURM queues what doesn't fit.

```bash
tmux new -d -s plague-anthroponotic-check "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_anthroponotic_check.yaml 2>&1 | tee ~/Work/plague_anthroponotic_check_fitter.log"
tmux new -d -s plague-anthroponotic "OMP_NUM_THREADS=1 ../../../.venv/bin/june-fit fit fit_anthroponotic.yaml 2>&1 | tee ~/Work/plague_anthroponotic_fitter.log"
```

Watch with `status`/`best fit_anthroponotic.yaml`.
