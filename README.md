# june-fit

Fits a handful of marked parameters of an opaque, expensive simulation model (JUNE2, or a stand-in) to real epidemic data by Bayesian optimisation. Terms as in [CONTEXT.md](CONTEXT.md).

## Install

```bash
uv sync
uv run june-fit --help
```

## Usage

```bash
june-fit validate fit.yaml          # every load and render check; never runs the model
june-fit render fit.yaml --out DIR  # render the templates with the initial values into DIR
```

`june-fit rescore fit.yaml` scores every complete Trial not yet scored by the current evaluate command (its `evaluator_id`), as evaluate-only jobs through the configured backend. The model is not rerun, no Trial is added and the Study is untouched. Each job runs in `trial-NNNN/rescore/<evaluator_id>/` with `{result_path}` pointing there, so the Trial's own `result.json` and logs are kept. A failed evaluation is reported, left unscored and makes the exit code 1; the next `rescore` evaluates that Trial again from scratch, as it does any rescore left by an interrupted run. `status` and `best` then rank by the new scores.

`june-fit fit fit.yaml --new-study` starts a new Study in the same Trial database, seeded with every complete Trial that has the current spec hash and a score by the current evaluator; plain `fit` then resumes it. Use it after a spec change (plain `fit` refuses; nothing is seeded) or after `rescore` under a changed evaluator (rescored Trials are seeded). Add `--seed-from EARLIER_FIT_YAML` after widening or narrowing parameter bounds: the earlier spec's Trials are seeded too, minus any outside the current bounds. It is refused if the two specs differ in anything but bounds. Keep the earlier spec beside the current one so its relative paths resolve the same. Refused while any Trial is still running: run plain `fit` to collect them first. `status`, `best` and `rescore` still cover every Trial.

`june-fit fit second.yaml --new-study --seed-from first.yaml --seed-at NAME=VALUE` seeds a Fit from an earlier one that lacks one of its Fit parameters. VALUE is what that parameter had, in effect, in the earlier Trials (e.g. 1 for a new multiplier); repeat `--seed-at` for each added parameter.

- **The earlier Fit** may have its own templates and `trial_root`, and may still be running. It is only read. Without `--seed-at`, `--seed-from` also accepts another `trial_root`, if the specs differ only in bounds.
- **The check.** For every Trial to be seeded, the new spec is rendered with that Trial's values, seed and paths, plus VALUE, and compared with the configs that Trial ran. YAML is compared by content (comments, layout and `1` against `1.0` don't count; key order does), other files by bytes. One difference refuses the whole request, so make the new templates reproduce the old ones at VALUE.
- **Must also match:** workdir, run command with its run_vars filled in, `seed`, `seed_policy`, the Evaluator id, and the shared parameters' scale and type. Bounds may differ: Trials outside the new ones are counted and left out.
- **Not checked:** the model build and the contents of data files named by path, as these are outside the spec hash too. Don't seed across a rebuild that changes the model's results.
- **Nothing to seed** from the earlier Fit is an error, not an unseeded start.
- **Random startup.** Seeds count towards `GPSampler`'s `n_startup_trials` (default 10) but all sit at one value of the new parameter. Set `minimiser.sampler_kwargs.n_startup_trials` to the number of seeds plus the random Trials you want; `fit` warns, with the number of seeds, if they use it up.
- **Later Studies.** Seeds aren't rows in the new Trial database, so a later `--new-study` needs the same `--seed-from` and `--seed-at` to keep them.

`june-fit landscape fit.yaml [--out landscape.html] [--log-loss]` writes one self-contained HTML page (it opens offline) of plots of loss against the Fit parameters: loss against each parameter with its lowest-loss profile, a corner of pair plots coloured by loss rank, a corner of interpolated log10-loss contours, parallel coordinates, Optuna's PED-ANOVA importances, and the Trials on the plane of the first two principal components of their standardised parameters, with every component's equation. A collapsible explanation follows each plot. It draws from the Trial database, not the Study: every Study's complete Trials scored by the current evaluator (or `--evaluator-id`), minus any outside the current bounds. It reads the status snapshot, so it works while a fitter runs. `--log-loss` puts the loss axis of the first plot on a log scale.

`render --out DIR` treats DIR as the config dir: `{{ config_dir }}` and `{{ trial_dir }}` both resolve to DIR and `trial_id` is `render`. DIR must be absent or empty.

## fit.yaml

```yaml
name: covid_wave1                 # required; identifies jobs and trial dirs
templates: templates              # required; template dir, relative to fit.yaml
render_glob: ["**/*.yaml", "*.csv"]  # required; files rendered, relative to the template dir root (Path.glob); all others copied verbatim
seed: 42                          # required; non-zero integer
seed_policy: fixed                # optional; fixed (default): every Trial gets `seed`; per_trial: each Trial gets a hash of `seed` and its trial number (a Retry keeps its original's)
workdir: .                        # optional; where commands run (default: fit.yaml's dir)
trial_root: trials                # optional; Trial database, journal and trial dirs (default: <fit.yaml dir>/trials)
allow_template_dir_refs: false    # optional; true turns off the leak guard (see Render checks)

params:                           # Fit parameters, keyed by name
  infectiousness_scale: {bounds: [20.0, 60.0], scale: linear, initial: 39.8}
  seed_multiplier:      {bounds: [0.1, 10.0], scale: log, initial: 1.0}
  ignition_offset:      {bounds: [-10, 10], type: int, initial: 0}

run_vars:                         # user constants, usable in commands and templates
  world: /nobackup/worlds/england.h5

run: disease_sim --config {config_dir}/simulation.yaml --world {world} --seed {seed}
evaluate: python evaluate.py --run-dir {trial_dir} --out {result_path}
cleanup: python shrink.py --run-dir {trial_dir}   # optional; see Cleanup
```

Built-ins `trial_dir`, `config_dir`, `seed`, `trial_id` and `result_path` are available in templates and commands and cannot be redeclared. The evaluate command must write its result to `{result_path}` (in a Trial, `{trial_dir}/result.json`), so `rescore` can send it elsewhere. Commands may use only built-ins and `run_vars` as `{name}` placeholders.

## The job script

Each Trial's `job.sh` changes to `workdir`, runs `run`, then runs `evaluate` only if `run` exited 0, then runs `cleanup` (if set) only if `evaluate` exited 0. It records the exit codes in `exit_codes.json` as `{"run": …, "evaluate": …}`, plus `"cleanup": …` when the spec has a `cleanup`; a step that did not run is `null`. A successful evaluate is recorded before the cleanup starts, so a job killed during its cleanup still has its score. The job's exit status is evaluate's. Rescore jobs only evaluate.

## Cleanup

`cleanup` is an optional command that shrinks a scored Trial's model output, for example by writing a summary and deleting the large files (ADR-0003). It is filled like `run` (built-ins and `run_vars`) and runs in `workdir`, last in the Trial's job, after `run` and `evaluate` have both exited 0. Its filled command is written to the Trial dir as `cleanup_command`. It is not in the spec hash, so you can change it and resume.

- It may touch only the model output. The fitter's own files in the Trial dir (`config/`, `manifest.json`, `result.json`, `exit_codes.json`, `job.sh`, `job.out`, `job.err`, `evaluator_*`, `cleanup_command`, `rescore/`) are off limits. This is not enforced.
- A failed cleanup never fails the Trial: its score stays valid and its output stays in place. `fit` warns, naming the Trial and its logs, and `status` lists the complete Trials whose cleanup failed. Nothing deletes that output automatically.
- If the first Trial of a Study (or its Retry) fails its cleanup, the setup is broken and `fit` stops. Later failures are only warned about and counted.
- `rescore` never runs it. A Rescore reads only what the cleanup left, so your evaluator must read the kept output as stored.

## Execution

```yaml
execution:
  backend: slurm                  # local (default) or slurm
  max_concurrent: 3               # Trials running at once
  poll_interval: 30               # seconds between polls of every running job
  smoke_run_alone: true           # default; false submits up to max_concurrent from the first Trial
  slurm:                          # only with backend: slurm
    time: "04:00:00"              # required; quote it (YAML reads an unquoted 04:00:00 as a number)
    partition: cpu                # -p
    qos: long-cpu                 # -q
    account: proj42               # -A
    nodes: 1                      # -N
    ntasks: 32                    # -n
    cpus_per_task: 1              # -c
    mem: 16G                      # --mem
    extra_args: ["--exclusive"]   # passed to sbatch verbatim
```

On `slurm`, each Trial's `job.sh` is submitted with `sbatch --parsable -o <trial dir stdout> -e <trial dir stderr> -J jf-<name>-<fit token>-<n>` plus the flags above. The settings are passed only as `sbatch` flags, so `job.sh` and the Trial dir are the same on both backends; `fit` and `validate` print the resolved flags. All running jobs are polled with one `sacct` call per `poll_interval`. SLURM's verdict decides time and memory kills (Resource-limit failures) and node failures and preemption (Infrastructure failures); otherwise the job script's exit codes decide, as on `local`. None of these settings are in the spec hash, so you can raise `time` or `mem` and resume.

A Study's first Trial (its smoke run of the initial values) normally runs alone, so a broken setup costs one run. With `smoke_run_alone: false`, `fit` submits up to `max_concurrent` Trials at once from the start. A broken setup still stops the fit when the first Trial fails, but the Trials started alongside it run to the end first. It is not in the spec hash, so you can change it and resume.

Resume works as on `local`. Ctrl-C detaches and exits 130, leaving the SLURM jobs running. A restarted `fit` collects every job it recorded, including any that finished while it was down. A job submitted just before the fitter died, before its id was recorded, is found by its name with `sacct --name`. The fit token in the name means a job of another fit with the same `name` (another `trial_root`, or a wiped database) is never adopted.

Let the run command learn its rank count from SLURM, so `ntasks` is written once:

```yaml
run: mpirun -n "${SLURM_NTASKS:-4}" disease_sim --config {config_dir}/simulation.yaml --seed {seed}
```

`${SLURM_NTASKS:-4}` is expanded by the job's shell, not by june-fit; the `:-4` is the count used on `local`. Keep `trial_root` and `workdir` on a filesystem every node sees (not `/tmp`). Jobs inherit the fitter's environment (`sbatch` exports it), so run `fit` with the venv that has your evaluator's dependencies activated.

`rescore_execution` takes the same fields as `execution` except `smoke_run_alone` and, if present, is used by `rescore` in place of it (never merged), e.g. a shorter `time` since rescores only evaluate. `examples/seir/fit_slurm.yaml` is a working NCC configuration with both blocks.

## Templates

Put Jinja2 placeholders in a copy of the model's config dir. An undeclared placeholder is an error (`StrictUndefined`), never an empty string. Refer to sibling config files as `{{ config_dir }}/x.yaml` so a rendered trial dir is self-contained.

Dates: `{{ '2020-02-08' | shift_days(ignition_offset) }}` adds whole days to a `YYYY-MM-DD` or `YYYY-MM-DD HH:MM` string and keeps its format. `n` must be an integer (declare the param `type: int`).

**Convention: templates are arithmetic only.** Use placeholders, arithmetic and simple filters, e.g. `{{ beta }}` or `{{ (0.8 * beta) | round(4) }}` for a Linked parameter. Do not use loops, conditionals, includes or macros. This is not enforced; it keeps configs reviewable and every rendered value traceable to the Fit parameters.

## Render checks

Every render (validate, `render --out`, each Trial) fails, with no output left behind, if:

- a Fit parameter is declared but used in no rendered template, or a run_var is used in neither a template nor a command (built-ins are exempt);
- a rendered `.yaml`/`.yml` file does not parse (error gives file and line);
- rendered text refers to the template dir (error gives file and line). The absolute path matches anywhere; the workdir-relative path (e.g. `templates`) only as a path, i.e. at a line start or after whitespace, a quote or `=:,[(`, optionally behind `./`, and ending at `/`, whitespace, a quote or end of line. Set `allow_template_dir_refs: true` to turn this off. Verbatim-copied files are not scanned.

Each render reports a config hash: SHA-256 over the rendered dir's files in sorted relative-path order (path, size, bytes). Same values, same hash; any changed byte or path changes it.

## Tests

```bash
uv run pytest            # fast tests
uv run pytest -m slow    # full fits, minutes
uv run pytest -m slurm   # on an NCC login node: submits real jobs (see examples/seir/README.md)
```
