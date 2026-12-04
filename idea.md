# Architecture idea

Goal: fit a handful of parameters so a simulation (JUNE2, or a fake SEIR model while developing) matches real-world data, e.g. COVID 2020 first wave, or black death historical data. The fitter treats the model's configs as opaque files: only the parameters the user marks are visible to it.

## What the user is responsible for

### (a) Model configs
- The user creates every config file the model uses and makes sure they are correct.
- Templates with placeholders are not valid YAML, so the model cannot read them directly. `render` (see below) fills in the `initial` values to produce a runnable base config.

### (b) Marking fit parameters
- Put Jinja2 placeholders in the config files themselves, e.g. `{{ infectiousness_peak }}`.
- Render with `StrictUndefined`, so an undeclared name is an error.
- By convention, use only substitution and arithmetic, e.g. `{{ 0.8 * infectiousness_peak }}` for linked parameters and fixed ratios. Filters such as `round` are fine. No loops, conditionals or includes.
- It is plain text rendering, so it works in any file format: YAML, CSV seeding schedules, the SEIR model's config, and so on.
- Checks: every declared parameter must appear at least once, and every placeholder must be declared.
- Rejected alternative: comment markers (`scale: 1.0  # fit: infectiousness_peak`). The file stays valid, but this cannot express linked parameters and does not work for CSV.

### (c) `fit.yaml` (small)
It holds only these:
- **Fit parameters:** name, bounds, linear or log scale, initial value.
- **Config template directory.**
- **Run command template**, e.g. `mpirun -n 32 disease_sim --config {config}/simulation.yaml --runs-dir {trial_dir} --seed {seed}`. This is what makes JUNE2 and SEIR interchangeable to the frame.
- **Evaluator command:** named explicitly in `fit.yaml`.
- **SLURM settings:** partition, ranks, time limit, maximum number of concurrent jobs.
- **Minimiser settings.**
- **Seed policy:** for now, one fixed seed for every trial.

### (d) Evaluator (a separate program the user writes)
- It cannot be generic: it depends on exactly which data exists. Its contract is always the same:
  - **In:** the trial's run directory. This includes the slim events file and the manifest or configs, which hold e.g. `start_date`. Paths to the real data come from the evaluator's own settings.
  - **Out:** `result.json` with:
    - `loss`: a scalar to minimise;
    - optional `residuals` or `terms`: a vector, e.g. the loss for each target;
    - optional `diagnostics`;
    - `status`.
  - **Failure:** `loss` is NaN or `status` is not ok. The frame decides what to do with the trial.
- Run it as its own process: `evaluate --run-dir X --out result.json`. It can then be written in any language and rerun later.
- **Inside the evaluator:**
  1. Extract the series it needs (e.g. daily deaths by region, hospital admissions) from the slim events file.
  2. Compare them with the real data.
  3. Return the error.
- **Events output:** it is up to the user to set the events options so that only what the evaluator needs gets written. The slim events file is then small enough to keep. A changed evaluator means rescoring old trials, not rerunning them.

## Generic parts of the tool

### (e) Frame (the code that runs one trial)
For each trial it:
1. creates a trial directory;
2. copies the templates and fills in the placeholders with the sampled values;
3. records the parameter values, seed, config hash and spec hash;
4. runs the run command;
5. runs the evaluator;
6. returns the result, plus the host and wall time.

**Execution layer:** a small pluggable layer under the frame with one interface: `submit(trial) → job_id`, `poll(job_id) → state`, `cancel(job_id)`. Two versions:
- **`local`:** runs as a subprocess, for the fake SEIR model and testing.
- **`slurm`:** the fitter runs on the cluster itself, not over ssh.
  - It writes an `sbatch` script per trial that runs the sim and then the evaluator, so evaluation happens on the compute node, not the login node. It then submits the script.
  - It checks job state with `squeue`/`sacct`, and picks up `result.json` when the job finishes.
  - A job that fails, hits its time limit or has no `result.json` is recorded as a failed trial.

Up to `max_concurrent` jobs run at once. When one finishes, its result goes to the minimiser and a new trial is submitted. Plan for about 3 concurrent jobs; more nodes may sometimes be free.

**Filesystem:** the login and compute nodes share a filesystem, but not `/tmp`. Everything a job reads or writes must sit on the shared filesystem: trial directories, rendered configs, the sbatch script, and `result.json`. Never use `/tmp` or Python's `tempfile` defaults. The trial root is set in `fit.yaml`.

**The fitter is a long-running process** that runs on the login node as a normal program (e.g. under tmux). If it dies, restarting it resumes from the trial database, and job IDs that are still running are picked up again rather than resubmitted.

**Trial record:** the frame owns a trial database (params, status, loss, host, wall time, hashes) alongside the trial directories, so any trial can be reproduced or rescored.

### (f) Minimiser
- An ask/tell loop over the frame with N workers, one per free node.
- Trials finish out of order (they take roughly 2.5 to 4.5 hours, varying a lot), so a new trial is handed out as soon as any finishes.
- Optuna with a persistent study gives resuming and ask/tell for free.
- With few, costly runs (about 15 to 20 a day), prefer a GP Bayesian optimiser over TPE. Keep the optimiser swappable.

### (g) Validation mode
Render the templates with the `initial` values, then run the model and the evaluator once through the execution layer, with no fitting. This checks the contract before compute is spent.

## Other commands
- `render`: fill in a template directory, using the `initial` values or a given trial's values, to produce a runnable config.
- `rescore`: rerun a new evaluator over old trial directories.
- `status`: summarise the fit so far.
- `best` / `apply-best`: write the filled-in configs of the best trial.

## First version
Use a fake SEIR backend:
- a toy model with its own config containing `{{beta}}` (or `{{infectiousness_peak}}`);
- its own run command, writing a slim output of daily deaths and hospital admissions;
- an evaluator that follows the same contract.

Option: generate fake "real" data from known parameters, then check that the fit recovers them.

After that, the JUNE2 version:
- fit `transmission.max_infectiousness.scale` in `disease.yaml` with a uniform multiplier;
- targets: daily deaths by region (ONS via the UKHSA archive) and hospital admissions by nation.

## Open questions
None currently.
