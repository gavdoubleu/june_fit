# Fake SEIR backend

A small stochastic SEIR-H-D model over four Regions in two Nations, used to check that
june-fit recovers known Truth parameters (`beta`, `ignition_offset`) from synthetic Targets.

| File | Role |
|---|---|
| `model.py` | The Model: reads a rendered `seir.yaml`, writes `output/daily.csv` |
| `evaluate.py` | The evaluator: scores `daily.csv` against `data/` and writes `result.json` to `{result_path}` |
| `templates/seir.yaml` | Jinja template june-fit renders per Trial |
| `data/truth_seir.yaml` | Hand-written config at the Truth parameters |
| `data/truth.json` | Truth parameters, truth seed and truth config name |
| `data/deaths.csv`, `data/admissions.csv` | Synthetic Targets |
| `make_data.py` | Regenerates the Targets from the truth config |
| `fit.yaml` | The fit spec: 40 Trials of `GPSampler`, local backend |
| `fit_slurm.yaml` | The same fit through SLURM on NCC: 1-task jobs on qos `debug`, 3 at once; Trials go under `trials_slurm/` |

## Commands

Run from the repo root.

Regenerate the synthetic Targets (deterministic):

```sh
(cd examples/seir && uv run python make_data.py)
```

Check `fit.yaml` and render the initial values:

```sh
uv run june-fit validate examples/seir/fit.yaml
```

Run the fit (Trials go under `examples/seir/trials/`, which git ignores):

```sh
uv run june-fit fit examples/seir/fit.yaml
```

Print the best Trial:

```sh
uv run june-fit best examples/seir/fit.yaml
uv run june-fit best examples/seir/fit.yaml --json
```

Run the slow recovery test (works on a copy in a temp dir; skipped by a plain `pytest`):

```sh
uv run pytest -m slow
```

On an NCC login node, run the same fit through SLURM. Activate the venv first: `sbatch` exports `PATH`, so the
jobs' `python` is the venv's and can import june_fit.

```sh
source .venv/bin/activate
june-fit validate examples/seir/fit_slurm.yaml   # prints the sbatch flags
june-fit fit examples/seir/fit_slurm.yaml
```

Run the real-cluster acceptance test (6 Trials of `fit_slurm.yaml`, a killed and restarted fitter, then a
rescore; it submits real jobs and is skipped by a plain `pytest`):

```sh
uv run pytest -m slurm
```

It works on a copy under `JUNE_FIT_SLURM_DIR` (default `~/.cache/june_fit_slurm_tests`), because compute nodes
cannot see the login node's `/tmp`.

## Warning: template and truth config can drift

`templates/seir.yaml` and `data/truth_seir.yaml` are separate files with no link between them.
Every setting other than the Fit parameters (populations, rates, probabilities, coupling,
seed dates, end date) must match in both. If you change one, change the other and rerun
`make_data.py`. Otherwise the fit chases Targets made by a different model and recovery fails
for no visible reason.
