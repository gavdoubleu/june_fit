# Plan: Fake SEIR backend

> Source PRD: `tmp/prds/fake-seir-backend.md` (ticket [#10](https://github.com/gavdoubleu/june_fit/issues/10), design [#6](https://github.com/gavdoubleu/june_fit/issues/6))

## Architectural decisions

These apply to every phase:

- **Location:** everything is in `examples/seir/`. The fitter never imports it. Only the evaluator imports june_fit (the loss helpers).
- **Run command:** `python {workdir}/model.py --config {config_dir}/seir.yaml --out {trial_dir}/output --seed {seed}`. Seed 0 is rejected.
- **Evaluate command:** `python {workdir}/evaluate.py --trial-dir {trial_dir} --data {data_dir}`, with `data_dir` set in `run_vars`.
- **Config shape (`seir.yaml`):** `start_date`, `end_date`, `dt`, `coupling`, `rates` (latent, infectious, hospital), `probabilities` (hospitalisation, death_in_hospital), `nations` (name → transmission), and `regions` (a list of name, nation, population, seed_date, seed_count). Unknown keys are an error.
- **Model output:** `output/daily.csv` with `date, region, nation, deaths, admissions`. One row per Region per day, zeros included.
- **Data files:** `data/deaths.csv` (`date, region, deaths`), `data/admissions.csv` (`date, nation, admissions`), `data/truth.json` (Truth parameters, truth seed, and the name of the truth config), and the hand-written truth config.
- **Regions:** A1 500k and A2 200k in Nation A; B1 150k and B2 50k in Nation B. Base seeding dates are 2020-02-20, 02-27, 03-01 and 03-05, with 10 seeds each. Base `start_date` is 2020-02-18 and `end_date` is fixed at 2020-07-31.
- **Fit parameters:** `beta` is a float on a log scale in [0.25, 1.0], initial 0.75. `ignition_offset` is an int in [−14, 14], initial 7. Nation B's transmission is `{{ 0.8 * beta }}`.
- **Truth:** β* = 0.5, offset* = 0, truth seed 20200101, fit seed 42.
- **Loss:** core Poisson deviance (μ floored at 1), normalised per Data source, with Shares deaths 0.7 and admissions 0.3. It is scored over the date range of the data, and days the model did not cover count as zero.
- **Dependencies:** numpy and PyYAML. No pandas.

---

## Phase 1: Model, template and validate

**User stories:** 1–17, 29–33

### What to build

The chain-binomial SEIR-H-D model and its CLI, which checks the config and writes `daily.csv`. Also the `seir.yaml` template, with `beta`, the Linked `0.8 * beta`, and Ignition and start dates shifted by `shift_days`. Also the worked `fit.yaml` (no evaluator wiring needed yet beyond a valid command string) and a git-ignore entry for `trials/`. To check it end to end: `june-fit validate`, then `june-fit render --out`, then run `model.py` on the rendered config by hand.

### Acceptance criteria

- [ ] `june-fit validate examples/seir/fit.yaml` passes.
- [ ] `june-fit render --out DIR` followed by `model.py` writes `daily.csv` with the agreed columns and a row for every Region and every day.
- [ ] The same config and seed give byte-identical output, and seed 0 is rejected.
- [ ] A bad config (unknown key, non-positive population, seeding date outside the run) exits non-zero with a clear message.
- [ ] Changing `ignition_offset` visibly shifts the epidemic, and there are no counts before a Region's seeding date.
- [ ] `examples/seir/trials/` is git-ignored.

---

## Phase 2: Synthetic data

**User stories:** 25–28

### What to build

The hand-written truth config at β* = 0.5 and offset* = 0, and `make_data.py`. The script runs the model on the truth config with the truth seed, aggregates to the Target shape (deaths per Region, admissions per Nation) and writes the data files and `truth.json` deterministically. The generated `data/` is committed.

### Acceptance criteria

- [ ] `make_data.py` writes `deaths.csv`, `admissions.csv` and `truth.json` in the agreed shapes.
- [ ] A rerun produces no git diff (rows sorted, formatting fixed).
- [ ] `truth.json` records β*, offset*, the truth seed and the name of the truth config.
- [ ] The data is committed, and every Region shows a clear epidemic curve, including B2.

---

## Phase 3: Evaluator and one-Trial fit

**User stories:** 18–24

### What to build

`evaluate.py`. It reads the trial's `daily.csv` and the data, sums admissions to Nation, aligns on the data dates with zero-fill, and computes the loss with the core loss helpers. It writes `result.json` (`loss`, `status`, `terms.deaths`, `terms.admissions`) through the core writer. Missing or malformed output gives a non-ok status with a reason and a non-zero exit. The evaluate command is wired into `fit.yaml`. To check it end to end, run a `june-fit fit` with `n_trials: 1` on the local backend.

Needs Core [#22](https://github.com/gavdoubleu/june_fit/issues/22) (first complete fit) and [#30](https://github.com/gavdoubleu/june_fit/issues/30) (loss helpers).

### Acceptance criteria

- [ ] A one-Trial `june-fit fit` on the example completes with a finite loss recorded in the Trial database.
- [ ] `result.json` follows the core contract and has `terms` for `deaths` and `admissions`.
- [ ] If the model output is deleted, the evaluator gives a non-ok status with a reason, and the fitter records a Model failure.
- [ ] The evaluator leaves the trial output and the data unchanged.

---

## Phase 4: Recovery test and README

**User stories:** 34–38

### What to build

A pytest marked `slow`, skipped by default and run with `-m slow`. It copies `examples/seir/` into `tmp_path`, lowers `poll_interval`, runs the full 40-Trial `june-fit fit` (`max_concurrent: 1`, fixed sampler seed), reads `june-fit best --json`, and checks the result against `truth.json`. It also checks that the loss at truth is below the loss at initial. Add a README for `examples/seir/` with the regenerate, validate, fit and best commands, and the note about drift between the template and the truth config.

### Acceptance criteria

- [ ] `pytest -m slow` passes: `|β̂/β* − 1| ≤ 5%` and `|offset̂ − offset*| ≤ 1`.
- [ ] Loss at truth < loss at initial.
- [ ] The default `pytest` run skips the slow test.
- [ ] The test writes nothing into the repo.
- [ ] The README commands work as written.
