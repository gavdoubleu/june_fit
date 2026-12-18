# Plan: fit --new-study

Ticket: [Core: fit --new-study](https://github.com/gavdoubleu/june_fit/issues/29) (user story 47). Glossary: `CONTEXT.md` (**Study**, **Trial database**, **Evaluator id**). ADR-0001, ADR-0002 hold.

Decisions (user, 2026-12-09):
- Seeds = complete Trials with current spec hash AND a score under current evaluator_id. Other hash → not seeded (old losses describe another model; GP never discards a seed). After model/config change: new Study starts empty.
- Evaluator-only change without rescore: not refused; hint `N complete Trial(s) with this spec are unscored by evaluator <id>; run rescore first to seed them`.
- Refuse `--new-study` while any Trial is rendered/submitted: resume current Study first.
- New Study opens with a smoke run: first Trial of the Study, initial values, alone, Model failure aborts.
- `n_trials` counts complete Trials run in current Study; seeds not counted.
- Names: first Study `<name>`, then `<name>-2`, `<name>-3`…; latest `studies` row = current Study; plain `fit` resumes it (spec hash check vs it). `--new-study` with no Study = ordinary first fit.
- status/best/rescore unchanged (rank all Trials by evaluator).

Constraints: schema unchanged (study rows already exist; current = latest rowid). Trial numbers stay global. Tests: external state only (CLI, files, DB rows, journal via optuna load), no patching. One commit per phase; fast suite green after each.

## Phase 1: Current Study, scoped reads
- `TrialStore`: `current_study() -> (name, spec_hash) | None`; `add_study(name, spec_hash)`; study-scoped variants for `trials`, `count_complete`, `unretried_failures`, `first_trial_number`.
- `TrialLedger.open(spec, store)`: current Study or create `<name>`; hash check vs current. Ledger exposes Study-scoped reads to lifecycle/loop; `sync_study` uses current Study's Trials only.
- Lifecycle: smoke run = no Trial yet in current Study (not `trial_number == 1`); `is_first_trial` = chain root is Study's first Trial; `due_retries`, `report_evaluator_change_since` scoped. FitLoop `slots`/budget use Study's complete count.
- No behaviour change for one-Study fits: existing suite green.

## Phase 2: --new-study (seed + run)
- `Minimiser.seed(trials_with_losses)`: `add_trials` of COMPLETE FrozenTrials (params, distributions, loss).
- `TrialLedger.open_new_study(spec, store, report)`: refuse if non-final Trials; name next free; delete leftover Optuna study of that name (crash between create and row); create, seed, then insert `studies` row (row = commit point). Report `new Study '<n>': seeded N Trial(s) scored by <id>`, skip counts, rescore hint.
- CLI `fit --new-study`; `run_fit(spec, new_study=False)`.
- E2E tests:
  - after rescore with changed evaluator, `--new-study` seeds rescored Trials (journal has N COMPLETE with rescored losses), then smoke run + new Trials; new Trials' `study_name` = `<name>-2`.
  - spec change: plain `fit` refused, `--new-study` succeeds, 0 seeds, runs n_trials new Trials.
  - old Study untouched: its journal trials + DB rows identical before/after.
  - refuse with in-flight Trial (Ctrl-C detach), exit 1.
  - evaluator-only change, no rescore: hint printed, 0 seeds.
  - resume after `--new-study` continues `<name>-2`.

## Phase 3: Docs
- `CONTEXT.md` (Study: one current per Trial database; seeded Trial), README/PRD CLI note if listed.

## Phase 4: Sampler seed per Study (fix: new Study replays earlier Study's draws)
Defect (code review #1, confirmed): `Minimiser` built before `seed()` → new Study offset 0 → same RNG state as first Study → random-phase draws (RandomSampler, TPE/GP startup) repeat earlier Study's params, many already Seeded Trials. Offset keyed on trial count alone can't fix it: counts collide across Studies.

Decisions (user, 2026-12-09):
- Sampler seed = `sha256(f"{seed}:{study_name}:{trial_count}") mod 2**32`, every Study alike; no first-Study special case. Deterministic given same seed, Seeded Trials, Study name ⇒ Studies reproducible when Model + Evaluator are.
- No backwards compatibility: no existing Trial database must replay under new code.
- `build_sampler(spec, study_name, trial_count)`; `Minimiser` passes both; `ledger.py` unchanged. Explicit `sampler_kwargs.seed` hashed same way; `None` stays unseeded. `mod 2**32` also fixes numpy `RandomState` overflow.
- Docstring: seed set per Study and per open, so no two Studies, nor two opens of one Study, share a random sequence.
- Known, unchanged: interrupted+resumed Study doesn't reproduce uninterrupted run.
- Test: one E2E in `tests/test_new_study.py`: `rescored_fit`, `n_trials: 3`, `fit --new-study`; no `toy-2` non-smoke params in `toy`'s params. Red on current code. Keep `test_resume.py::test_resumed_fit_does_not_replay_the_samples_of_its_first_start`.
- No CONTEXT.md change, no ADR.
- Done: new test green, `uv run pytest` green, one commit (git_commits skill, UK English).

## Phase 5: Seed from a Fit that lacks a parameter (`--seed-at`)
For growing a Fit one parameter at a time, the earlier Fit being a special case of the next (first user: the second COVID Fit).

- Proof, not trust: new spec rendered as each earlier Trial (its built-ins, seed, values + `--seed-at`) vs the configs that Trial ran (checked against its recorded `config_hash`), not vs a fresh render of the earlier spec. Every seeded Trial is checked: templates can agree at one value and differ at another.
- YAML compared as node trees, not loaded values: loading hides key order, duplicate keys, `true` == 1.
- `--seed-at` value typed as the sampler would give it: `1` → `1.0` for a float parameter.
- Earlier Fit read through `fit_status.load_view`: its status snapshot while a fitter holds the database.
- Zero seeds from another Fit: refused before any Study is made. `--new-study` with no Study and no other Fit: still an ordinary first fit.
- `n_startup_trials`: warned about, not changed; the spec stays the only source of sampler settings.
- Bounds-only `--seed-from`: still proved by hash alone.

## Unresolved questions
- None.
