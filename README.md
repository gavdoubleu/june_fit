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

`june-fit fit fit.yaml --new-study` starts a new Study in the same Trial database, seeded with every complete Trial that has the current spec hash and a score by the current evaluator; plain `fit` then resumes it. Use it after a spec change (plain `fit` refuses; nothing is seeded) or after `rescore` under a changed evaluator (rescored Trials are seeded). Refused while any Trial is still running: run plain `fit` to collect them first. `status`, `best` and `rescore` still cover every Trial.

`render --out DIR` treats DIR as the config dir: `{{ config_dir }}` and `{{ trial_dir }}` both resolve to DIR and `trial_id` is `render`. DIR must be absent or empty.

## fit.yaml

```yaml
name: covid_wave1                 # required; identifies jobs and trial dirs
templates: templates              # required; template dir, relative to fit.yaml
render_glob: ["**/*.yaml", "*.csv"]  # required; files rendered, relative to the template dir root (Path.glob); all others copied verbatim
seed: 42                          # required; fixed non-zero seed for every Trial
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
```

Built-ins `trial_dir`, `config_dir`, `seed`, `trial_id` and `result_path` are available in templates and commands and cannot be redeclared. The evaluate command must write its result to `{result_path}` (in a Trial, `{trial_dir}/result.json`), so `rescore` can send it elsewhere. Commands may use only built-ins and `run_vars` as `{name}` placeholders.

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
uv run pytest
```
