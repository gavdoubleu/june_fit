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
