# Plan: the first COVID Fit (GB 2020 first wave, Regional deaths)

> Hand-off from the wayfinder map [COVID 2020: plan the first Fit](https://github.com/gavdoubleu/june_fit/issues/73),
> written 2026-12-17. Terms: `projects/covid/CONTEXT.md` and the root `CONTEXT.md`. Each decision below gives the
> ticket that holds its reasoning; this plan does not repeat that reasoning. Model for the config files:
> `projects/plague/hamilton/`.

The work: write `projects/covid/fit.yaml` and `fit_check.yaml`, template the two Fit parameters, run one check Trial,
then launch. Every choice is made below. The only unknowns are the measurements the check Trial records.

## Decisions

### The Fit

- **Data**: ONS/NRS certificate deaths by date of occurrence, as **11 per-Region Data sources** (one per XLGU,
  counted at the person's home Region). Deaths only: no admissions.
  ([Targets](https://github.com/gavdoubleu/june_fit/issues/77), [series](https://github.com/gavdoubleu/june_fit/issues/74))
- **Fit parameters**: two, with no Linked parameters ([Fit parameters](https://github.com/gavdoubleu/june_fit/issues/79)):

  ```yaml
  params:
    # Median (lognormal `scale`) of disease.yaml's max_infectiousness; s: 0.5 stays fixed. R0 ≈ 6.7 × this.
    infectiousness: {bounds: [0.1, 2.0], scale: log, initial: 0.42}
    # Whole days added to every Ignition date and to the run start; the run end and policy dates stay put.
    ignition_offset: {bounds: [-21, 14], type: int, initial: 0}
  ```

- **Fixed, not fitted**:
  - Close-contact factor 2.0: `disease.yaml`'s `physical_contact` `mode_transmissibility_multiplier`. The respiratory
    multiplier stays 1.0. ([#79](https://github.com/gavdoubleu/june_fit/issues/79))
  - Every contact-matrix beta is 1.0 (the matrices were rebuilt from JUNE1 in 6a82589).
    ([contact-matrix defects](https://github.com/gavdoubleu/june_fit/issues/84), [betas](https://github.com/gavdoubleu/june_fit/issues/81))
  - No IFR scale and no compliance scale.
  - No face-covering Policies ([face coverings](https://github.com/gavdoubleu/june_fit/issues/83)).
  - Ignitions stay `exact`, not clustered.
- **One seed per Trial**: no repeats and no averaging. `seed_policy: per_trial`.
  ([seeds](https://github.com/gavdoubleu/june_fit/issues/80))

### Templates (`projects/covid/templates/`)

- **`disease.yaml`**: in the `max_infectiousness` lognormal, `scale: 1` becomes `scale: {{ infectiousness }}`. Use the
  same block `smoke/submit_core_scaling.sh` patches. Leave the `physical_contact` multiplier at the literal `2.0`.
- **`infection_seeds.yaml`**: each of the 11 Ignition `date:` lines becomes
  `date: "{{ '2020-02-08 08:00' | shift_days(ignition_offset) }}"`, with each Ignition's own date. The filter is
  core's (`renderer.py`) and keeps the `HH:MM`. The Ignitions are dated 2020-02-08 → 2020-02-22, so the offset range
  moves them to 2020-01-18 → 2020-03-07. Add a header line saying the dates are templated in june_fit, so my_june's
  `check` no longer applies to this copy.
- **`simulation.yaml`**:
  - `start_date: "{{ '2020-02-06' | shift_days(ignition_offset) }}"`, two days before the earliest Ignition, as the
    CONTEXT **Ignition offset** entry says. That runs 2020-01-16 → 2020-02-20 across the range. The snapshot's
    2020-02-01 is 7 days before; the cost estimates in #76 and #79 assumed it, so they overstate run length by 5 days.
  - `end_date: "2020-06-30"`, the same for every offset ([Scoring window](https://github.com/gavdoubleu/june_fit/issues/78)).
    The run is 146 days at offset 0, 167 at −21 and 132 at +14.
  - `checkpoint.enabled: false`. Restarts are out of scope, and the 2020-07-04 date is past the run end anyway.
  - `output:` keep the slim block already on `covid` (**done**, d97029e): `recorded_event_types: [deaths,
    hospital_admissions]`, no activities and no venue lookup. Admissions are recorded but not scored.
    ([outputs](https://github.com/gavdoubleu/june_fit/issues/75))
  - `random_seed: 12345` stays; the fitter's `--seed {seed}` on the command line sets each Trial's seed.
- **`policies.yaml`**: unchanged. Its earliest real Policy is 2020-03-12, after every possible run start, and
  Policies dated after 30 June never fire. Update its header, which says the run window is 2020-02-01 → 2020-07-31.
- **README "Changes from the snapshot"**: add the templated Ignition dates, the start and end dates, checkpoints off,
  and the `{{ infectiousness }}` placeholder.

### Evaluator (**done** on `covid`, aa675f2)

- `projects/covid/evaluate.py` scores raw daily deaths per Region with core **Poisson deviance** (μ floor 1), with no
  smoothing and no negative binomial. A Region with no model deaths is scored, not failed. The deviances are combined
  with design-effect **Shares**: n = population / 180k and ρ = 0.02, giving London 0.116 and North East 0.054.
  ([likelihood](https://github.com/gavdoubleu/june_fit/issues/88), [Shares](https://github.com/gavdoubleu/june_fit/issues/77))
- **Scoring window** 2020-03-01 → 2020-06-30 inclusive, on fixed calendar dates for every Trial
  ([#78](https://github.com/gavdoubleu/june_fit/issues/78)). Days before the run start count as 0 model deaths. A run
  that ends before 30 June is a Model failure.
- **Region lookup**: `data/build_region_lookup.py` builds a one-off person_id → Region table from the world.
  `data/region-lookup.npz` is a symlink to `/nobackup/klcn31/covid_fit/gb_2020/region-lookup.npz`. The table records
  the world's fingerprint. The Evaluator checks that fingerprint against the world at the run manifest's
  `lineage.world_path`, so `world` must be an absolute path.
- **No Cleanup** at first. The check Trial measures what a Trial leaves on disk. Add a Cleanup only if that is over
  ~1 GB.
- The command, as decided in the README, with paths relative to `fit.yaml` in `projects/covid/`:

  ```yaml
  evaluate: >-
    {evaluator_python} evaluate.py --trial-dir {trial_dir} --data {data_dir} --out {result_path} --run-id run
    --window-start 2020-03-01 --window-end 2020-06-30
    --design-effect-rho 0.02 --cluster-population 180000 --expected-count-floor 1.0
  ```

### Compute ([Trial cost](https://github.com/gavdoubleu/june_fit/issues/76))

- **16 ranks, one thread each, `mem: 128G`, one node per Trial**. Memory limits a 256 GB node to 2 Trials. Results do
  not depend on rank count, but N is in the `run` line, so changing it starts a new Study.
- **Wall time**: ~45 s per simulated day. That is ~1 h 50 min at offset 0 and ~2 h 10 min at −21, plus a few minutes
  of startup and merge. Set `time: '04:00:00'`. High-Infectiousness Trials that hit the limit become Model failures
  after one Retry; #79 accepted that.
- **`max_concurrent: 10`** (user, 2026-12-17). That is 160 cores and 1.28 TB on `shared`, alongside the plague Fit,
  and gives ~750 Trials a week.
- **Minimiser**: `GPSampler`, **`n_trials: 150`** (user, 2026-12-17), `max_hours: 96`. At 10 Trials running at once
  this takes about 1.5 days.
- Partition `shared`. The `run` line calls the `june2` env's `mpiexec` by absolute path, as in plague:

  ```yaml
  run: >-
    OMP_NUM_THREADS=1 /nobackup/klcn31/micromamba/envs/june2/bin/mpiexec -n 16 {disease_sim} --world {world}
    --config {config_dir}/simulation.yaml --runs-dir {trial_dir} --run-id run --seed {seed}
  ```

### `fit.yaml` (everything not decided above)

- `name: covid_2020_first`, `seed: 2020`, `seed_policy: per_trial`, `templates: templates`, `render_glob: ["*.yaml"]`.
  The outcome-rates CSV is copied, not rendered.
- `trial_root: /nobackup/klcn31/covid_fit/trials_first` (Lustre).
- `run_vars`:

  | Name | Value |
  |---|---|
  | `disease_sim` | `/home/klcn31/Work/JUNE/JUNE2/build/disease_sim` (the plague build: 0072654, `ENABLE_PROFILING=OFF`, june2 env), the one the #76 smoke runs used |
  | `world` | `/nobackup/klcn31/covid_fit/gb_2020/world_state_gb_2020.h5`, sha256 `ad9ff83c…1586` |
  | `domain_decomposition_dir` | `/home/klcn31/Work/JUNE/JUNE2/data/domain_decomposition/2021` |
  | `evaluator_python` | `/home/klcn31/Work/june_fit-covid/.venv/bin/python` (see Phase 1) |
  | `data_dir` | `data` |

- `execution`: `backend: slurm`, `poll_interval: 60`, `smoke_run_alone: true` (the first Trial runs alone and must
  pass before the rest are submitted), and `slurm: {partition: shared, time: '04:00:00', nodes: 1, ntasks: 16,
  cpus_per_task: 1, mem: 128G}`.
- `fit_check.yaml`: the same file with its own `name` (`covid_2020_first_check`) and its own `trial_root`
  (`/nobackup/klcn31/covid_fit_check/trials_first`), and `n_trials: 1`. Its single Trial runs at the initial values.

## Phases

1. **Python env for the worktree.** Make `~/Work/june_fit-covid/.venv` with `uv sync`. Then the COVID fitter and the
   Evaluator import `covid`'s `src/`, not the plague tree's. Core is identical on both branches today, but the plague
   tree may move during a live Fit. Run `PYTHONPATH=src python -m pytest projects/covid/tests` and the core tests.
2. **Templates.** Make the template edits above and add the README lines. Check the result with
   `june-fit render --out` at offsets −21, 0 and +14. Each must parse, the start must be 2 days before the earliest
   Ignition, and the end must be 2020-06-30.
3. **Configs.** Write `fit.yaml` and `fit_check.yaml`, run `june-fit validate` on both, and replace the README's
   "Open before a Fit" section with a pointer to this plan.
4. **Check Trial.** Run `fit_check.yaml` in tmux. Look for: Render → Run → Evaluate end to end, the run ending
   2020-06-30, no checkpoints written, the epidemic taking off, deaths in all 11 Regions, and a finite loss. Record
   the wall time, s/day, merge time, MaxRSS and disk use in the README. If the wall time is under 2 h 30, lower
   `time` to about 1.5 × the wall time; `execution` is outside the spec hash, so this does not change the Study.
5. **Launch.** Run `fit.yaml` in tmux session `covid-first`, logging to `~/Work/covid_first_fitter.log`. Watch the
   first ~10 Trials for failures, time-limit hits and Lustre load.

## Already in place

| Item | Where | State |
|---|---|---|
| Templates (my_june 1b2a72b + rebuilt contacts) | `projects/covid/templates/` | on `covid` (6a82589, 08d0182, d97029e, 00e8074) |
| Evaluator, Targets, Region lookup builder | `projects/covid/evaluate.py`, `data/` | on `covid` (aa675f2) |
| Region lookup | `/nobackup/klcn31/covid_fit/gb_2020/region-lookup.npz` | built; `data/region-lookup.npz` links to it |
| World | `/nobackup/klcn31/covid_fit/gb_2020/world_state_gb_2020.h5` | sha256 in `projects/covid/README.md` |
| `disease_sim` | `~/Work/JUNE/JUNE2/build/disease_sim` | ran these templates cleanly at 4/8/16 ranks (#76) |

## Out of scope (see the map)

Clustered Ignitions, checkpoint restarts, JUNE2 memory work to allow more ranks, held-out validation, admissions as a
Data source, face-covering Policies, and IFR or compliance scales.
