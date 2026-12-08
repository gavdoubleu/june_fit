# Plan: Evaluator drift guard

Mission: `/tmp/june_fit_missions/mission-evaluator-drift-guard.md`. Glossary: `CONTEXT.md` (**Evaluator**, **Evaluator id**, **Rescore**, Relationships). ADR-0001, ADR-0002 (`docs/adr/0002-record-the-evaluator-that-ran.md`) hold.

Decisions (user, 2026-12-08):
- Record what ran: prepare writes `evaluator_command` (id-form command: run_vars filled, built-ins as `{name}`) to the job dir; `job.sh` copies the script to `evaluator_script` just before evaluating. Collect computes recorded id from those two files with the one recipe in `evaluator.py`. No bash hashing.
- Fit, collect mismatch: record complete under recorded id, tell Study its loss (keeps `told_loss` = first score), then `EvaluatorChanged(FitLoopError)`: stop submitting, drain, raise; exit 1. First fatal wins; later mismatches in drain are recorded + reported, no second fatal.
- Prepare-time check before each `start()` (before `ask`): same stop, no Trial asked.
- Resume: one report line when current id ≠ first-score id of last complete Trial (complete only).
- Rescore: same two checks; mismatching result discarded (avoids duplicate-score collision), matching recorded; drain; CLI says rerun, exit 1. No cancelling.
- No `evaluator_command` in a job dir (older june-fit): use fit's/rescorer's id, unchecked.
- Copy fails: evaluate fails (`write_exit_codes 0 1`) → Model failure.
- Resume after an edit may stop at once (reattached Trial's recorded id ≠ resumed id): accepted; user restarts.
- Accepted gaps: edit between `cp` and interpreter read; script appearing after prepare when none existed then.

Constraints: golden ids unchanged (never edit literals); `result.json`, `exit_codes.json`, built-ins, schema, `manifest.json` keys unchanged. User-visible output only gains the messages below. Tests: external state only, no private names, no patching. One commit per phase; fast suite green after each.

Messages (wording may tighten in review):
- fit, per Trial: `{trial_name}: evaluator changed during the fit ({old} → {new}); scored under {new}`
- fit, fatal: `evaluator changed during the fit ({old} → {new}); stopped submitting. Resume to continue under the new evaluator; rescore to score earlier Trials under it.`
- resume: `resume: evaluator changed since trial {n} ({old} → {new}); the minimiser has losses from both`
- rescore, per Trial (failure line): `trial {n}: evaluator changed during the rescore ({old} → {new}); not scored`
- rescore CLI: `june-fit rescore: evaluator changed during the rescore ({old} → {new}); run rescore again`

Test technique: gate file. Run command (or evaluate, phase 3) blocks until `release` exists in workdir; test edits `evaluate.py`, then creates `release`. Fit scenarios in new `tests/test_evaluator_drift.py`; rescore in `tests/test_rescore.py`.

## Phase 1: Record files (scenario 2: unchanged evaluator)
- `JobDir`: `evaluator_command`, `evaluator_script` paths (so Trial and rescore dirs both have them).
- `evaluator.py`:
  - `Evaluator.id_command` (id-form command); `.of` uses it (recipe unchanged).
  - `recorded_evaluator_id(job_dir) -> str | None`: None if no `evaluator_command`; else sha256 of its text, + `b"\0"` + `evaluator_script` bytes if present; first 16 hex. Share the digest code with `.of`.
- `trial_frame.prepare` / `prepare_rescore` write `evaluator_command`.
- `evaluate_block`: if `evaluator.script`, `cp -- <script> <job_dir>/evaluator_script` before the command (no failure guard yet).
- Test: fit with unchanged evaluator; every Trial dir has both files, `evaluator_script` bytes = `evaluate.py`, recorded id = fit's id = score's id. Golden + quoting-agreement tests still pass (update agreement test if it compares the whole block).

## Phase 2: Collect-time check in fit (scenario 1)
- `poll_trial`: on complete, `scored_id = recorded_evaluator_id(trial_dir) or self.evaluator.id`; `record_complete(..., scored_id, ...)`. If ≠ `self.evaluator.id`: report per-Trial line; `TrialEnd.evaluator_change: tuple[str, str] | None`.
- `fit_loop`: `EvaluatorChanged(FitLoopError)`. `handle_end`: if `end.evaluator_change` and `self.fatal is None` → `stop_submitting(EvaluatorChanged(...))`.
- Test (gate on run): 2 Trials in flight, edit, release. Exit 1, message names both ids; drained Trials scored under new id; no Trial after stop; `best` loss = first score.

## Phase 3: Prepare-time check (scenario 3)
- `TrialLifecycle.evaluator_change() -> tuple[str, str] | None`: recompute `Evaluator.of(spec).id`, compare.
- `fit_loop.fill_slots`: before `start()`, if change and no fatal → `stop_submitting(EvaluatorChanged(...))`, return.
- No test (user, 2026-12-08): unlikely case; basic guard enough.

## Phase 4: Rescore (scenario 6)
- `Rescorer`: before each `start()`, recompute id; on change set `summary.evaluator_change`, stop starting. `finish`: `recorded_evaluator_id(rescore_dir) or self.evaluator_id`; mismatch → failure line, set `summary.evaluator_change`, no score; match → record.
- `run()` loop: stop filling `waiting` once `summary.evaluator_change` set; drain `running`.
- CLI: print change line, exit 1.
- Test (gate on evaluate): edit mid-rescore; mismatches listed + unscored, matches scored; exit 1; rerun scores rest under new id.
- Done as: gate Trial 1's evaluate, edit, release; Trial 1 scored (its copy predates the edit), no later rescore started, exit 1, rerun scores rest. The finish mismatch is untested: the script is copied when the job starts, so locally an edit can't come between prepare and copy (only queued jobs, e.g. Slurm, hit it).

## Phase 5: Resume (scenario 4)
- `TrialReads`: read-only `first_score(trial_id)` (evaluator_id + loss); `told_loss` uses it. No schema change.
- `recover`: after reattach, last complete Trial's first-score id ≠ `self.evaluator.id` → resume line.
- Reattached Trial scoring already from phase 2; test proves it.
- Test: fit with in-flight Trial, Ctrl-C detach; change evaluate command (run_var or text) + script; resume. Resume line present; reattached Trial scored under its recorded (old) id, then fit stops (phase 2).

## Phase 6: Legacy dir + copy failure (scenarios 5, 7)
- Test 5: detach with a Trial in flight, delete its `evaluator_command`, edit script, resume: scored under resumed fit's id, no stop.
- `evaluate_block`: `cp ... || { write_exit_codes 0 1; exit 1; }`.
- Test 7: script deleted after prepare (gate on run) → Model failure recorded.

## Unresolved questions
- None.
