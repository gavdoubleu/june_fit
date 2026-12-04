# Optuna sampler for async, noisy, expensive BO

Ticket: #2. Setting: ask/tell, ~3 concurrent trials of 2.5–4.5 h, noisy objective, ~15–20 evaluations/day, a handful of continuous params (some log-scale).

Sources read: Optuna 5.1.0 wheel source (latest on PyPI, Dec 2026), optuna-integration 5.1.0 source, BoTorch 0.18.1 source, Optuna GitHub release notes v3.6.0–v5.1.0 (`gh release view -R optuna/optuna`).

## 1. GPSampler: version, maturity, log scale

- Added in **v3.6.0** (#5185) as a lightweight native GP sampler; torch + scipy needed (CPU fine). [release v3.6.0; `optuna/samplers/_gp/sampler.py` docstring]
- **Stable API since v5.0.0** ("Stabilize `GPSampler`", #6715). Before that experimental. [release v5.0.0]
- Model: Matérn-5/2 ARD kernel, hyperparams by MAP with Gamma priors on kernel scale and noise variance; acquisition logEI (single objective). [sampler.py docstring; `optuna/_gp/prior.py`]
- **Log scale**: `FloatDistribution(log=True)` is mapped to log space before normalisation (`_ScaleType.LOG`, `math.log(low/high)`). [`optuna/_gp/search_space.py` l.52, 131–147]
- Startup: first `n_startup_trials=10` *completed* trials use `independent_sampler` (default `RandomSampler`). [sampler.py `__init__`, `sample_relative`]
- Single-objective unconstrained path uses only `COMPLETE` trials for the GP. [sampler.py `sample_relative`]

### BoTorchSampler (optuna-integration)
- Lives in `optuna_integration.BoTorchSampler`; moved out of core in v3.6.0 (#5230). Still **`@experimental_class("2.4.0")`** in 5.1.0. [`optuna_integration/botorch/botorch.py`]
- Default single-objective: `logei_candidates_func` (`SingleTaskGP` + LogEI); with `consider_running_trials=True` switches to `qei_candidates_func`. [`_get_default_candidates_func`]
- Log params handled via `_SearchSpaceTransform(transform_log=True)`. [`optuna/_transform.py`]
- Advantage: custom `candidates_func` gives full BoTorch (e.g. `qLogNoisyExpectedImprovement`, fixed `train_Yvar`). Cost: extra heavy dependency, experimental, more code to own.

### vs TPE at this budget
- TPE (v5: multivariate + constant liar by default for single objective, #6746, #6738) is cheap and robust but needs many trials; with 10 random startup trials and ~100–200 total evals it is weak relative to a GP. Optuna's own docs pitch GPSampler for "only a small number of trials" [release v4.2.0 highlight]. No head-to-head benchmark at our exact budget found in primary sources; recommendation relies on that framing plus standard BO practice.

## 2. Pending (running) trials

- **GPSampler**:
  - v4.8.0: constant liar added (#6430), single-objective unconstrained only.
  - v4.9.0: Kriging Believer for constrained/multi-objective (#6481).
  - **v5.0.0: replaced by MC q-batch acquisitions** — `qLogEI` (single obj.) integrates over GP posterior samples at running points instead of a single fake value (#6640, #6715). [release notes v4.8.0, v4.9.0, v5.0.0]
  - Mechanism (5.1.0): `sample_relative` collects `RUNNING` trials whose params are known (from `trial.params` or params stored in system attrs `gp:relative_params:*` at ask time) and passes them to `acqf.qLogEI` with 128 QMC samples, sequential greedy. [sampler.py `sample_relative`, `_get_acqf_and_best_params`, `_get_params`; `optuna/_gp/acqf.py` `qLogEI`]
  - Always on; no flag. Ignored during startup phase (random sampler).
- **TPESampler**: `constant_liar=True` default since v5.0.0; running trials penalised. [`_tpe/sampler.py` docstring]
- **BoTorchSampler**: opt-in `consider_running_trials=True` → running params passed as `X_pending`. [botorch.py l.1114, 1209]
- Implication for us: call `study.ask(fixed_distributions=...)` so params are written to storage immediately; running jobs are then seen as pending by the next `ask`.
- **Zombies**: trials left `RUNNING` after a crash keep being treated as pending. Our fitter resumes and later `tell`s them, which is what we want — so do **not** enable `RDBStorage(heartbeat_interval=...)`, which would flip them to `FAIL`. Trials whose job is truly gone must be told `FAIL` explicitly. [TPE `constant_liar` note; `optuna/storages/_rdb/storage.py`]

## 3. Reporting failures

- `study.tell(trial, state=TrialState.FAIL)` (no values). Telling a NaN or non-float value also auto-converts to `FAIL` with a warning. [`optuna/study/_tell.py` `_check_state_and_values`, `_check_values_are_feasible`, l.140–155]
- GPSampler and BoTorchSampler use only `COMPLETE` (+ `RUNNING` as pending); TPE uses `COMPLETE`+`PRUNED`. `FAIL` trials are **ignored** by all three: no information, so the sampler may re-propose nearby. [sampler sources]
- `inf` values: GPSampler clips non-finite values to the finite min/max before fitting (`warn_and_convert_inf`, fix in v4.3.0 #5995). So `+inf` ≈ "as bad as worst seen". [`optuna/_gp/gp.py`]
- Penalty value (large finite loss) distorts the GP (standardisation, lengthscales). Better options:
  - Infrastructure failure (node died, timeout, missing `result.json`): `FAIL`, resubmit same params if wanted.
  - Parameter-caused failure (model blows up in a region): either `tell` `+inf` (clipped to worst observed) or use `trial.set_constraint(...)` before tell so GPSampler models feasibility (constrained logEI/qLogCEI). [sampler.py `_is_constrained_optimization`; release v5.0.0 deprecates `constraints_func` in favour of `set_constraint`]

## 4. `enqueue_trial` for the `initial` point

- `study.enqueue_trial(params, user_attrs=None, skip_if_exists=False)` creates a `WAITING` trial with `fixed_params` in system attrs. [`optuna/study/study.py` l.843]
- Next `study.ask()` pops the oldest `WAITING` trial first (`_pop_waiting_trial_id`, atomic state change to `RUNNING`). Suggested params in `fixed_params` take the enqueued value; missing ones fall through to the sampler. Out-of-range values warn but are still used. [study.py l.591, 1072; `optuna/trial/_trial.py` l.605–646]
- Use `skip_if_exists=True` so restarts do not enqueue it twice (not race-safe across processes; fine with one fitter process). [enqueue_trial docstring]
- Enqueued trial counts towards `n_startup_trials` once complete.

## 5. Noise / heteroscedasticity

- **GPSampler**: one homoscedastic Gaussian noise variance, learnt (Gamma(1.1, 30) prior, floor `1e-6`). Only switch: `deterministic_objective=True` (fixes noise to floor; experimental). No per-observation variance input. [sampler.py; prior.py]
- GPSampler's EI threshold is the **best observed** standardised value (`threshold = Y_feas.max()`), not a posterior-mean incumbent, so a lucky noisy draw can inflate the incumbent. [sampler.py `_get_acqf_and_best_params`]
- **BoTorch**: `SingleTaskGP` infers homoscedastic noise, or takes known per-point `train_Yvar` (fixed heteroscedastic). `HeteroskedasticSingleTaskGP` was **removed** (#2616, "persistent bugs"). `qLogNoisyExpectedImprovement` avoids the noisy-`best_f` issue. Via Optuna, needs a custom `candidates_func`; optuna-integration ships `qnei_candidates_func`. [`botorch/models/gp_regression.py` l.73–103, 215–218; `botorch/acquisition/logei.py` l.246; botorch.py l.412]
- Our seed policy (one fixed seed) makes runs repeatable per param point, but the loss surface is still rough across params; keep `deterministic_objective=False` so the learnt noise acts as a nugget.

## Recommendation

Use **`optuna.samplers.GPSampler` on Optuna ≥ 5.0** (pin `optuna>=5.0,<6`), persistent RDB (SQLite) study, ask/tell:

```python
sampler = optuna.samplers.GPSampler(
    seed=seed,
    n_startup_trials=6,                       # ~2 parallel rounds; enqueued initial counts
    deterministic_objective=False,
)
study.enqueue_trial(initial_params, skip_if_exists=True)
trial = study.ask(fixed_distributions=distributions)  # FloatDistribution(low, high, log=...)
...
study.tell(trial_number, loss)                              # success
study.tell(trial_number, state=optuna.trial.TrialState.FAIL)  # infra failure
```

- Pending trials handled automatically by `qLogEI` (≥ 5.0) — nothing to configure.
- No RDB heartbeat; fitter reconciles `RUNNING` trials against SLURM on restart.
- Infra failure → `FAIL`; param-caused failure → `+inf` (clipped) or `set_constraint`.
- Keep `BoTorchSampler` (+ `qnei_candidates_func`) as the swap-in if noise proves large enough that noisy-incumbent EI misbehaves, or if per-run variance estimates (`train_Yvar`) become available. TPE only as a cheap fallback/baseline.
- Do not pass `QMCSampler` as `independent_sampler`: GPSampler only calls `sample_independent`, which `QMCSampler` delegates to random [`optuna/samplers/_qmc.py` l.245–258]. For space-filling startup, enqueue a Sobol/LHS design instead.
- Startup count and noise effect are judgement calls; verify on the fake SEIR backend (known-parameter recovery) before JUNE2 runs.
