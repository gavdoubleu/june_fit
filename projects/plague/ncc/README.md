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
