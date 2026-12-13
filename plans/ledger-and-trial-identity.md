# Plan: thin TrialLedger, Trial identity, one retry-chain walk

Mission: `/tmp/june_fit_missions/mission-ledger-and-trial-identity.md` (problems 3–5). PRD: gh issue #32. Glossary: `CONTEXT.md`.

Decisions (user, 2026-12-08): reads via a read-only `TrialReads` view; identity object reaches store→lifecycle, named `TrialIdentity`; retry chain from one recursive CTE, `Retry` dropped; `told_loss`/`best` stay off `TrialReads`; Study read view out of scope.

Order P5 → P4 → P3. One commit per phase; fast suite green after each. Constraints from the mission hold (schema, output, ledger write order, pure policy, tests check external state only).

## Phase 1: Walk the retry chain once; drop `Retry`
- Store: `retry_chain(trial_id)` replaces `retried_trials`. One recursive-CTE query; whole chain incl. the Trial itself, oldest first. Root = `chain[0]`, earlier = `chain[:-1]`.
- Lifecycle: `pending_retries` → `due_retries()`, a generator of `TrialRecord`. `start` uses `next(..., None)` and `.params`/`.id`; `recover` counts them (report text unchanged).
- `poll_trial` reads the chain once, passes earlier classes to `recorded_class`/`retry_due`, and the chain to `trial_end(chain, ...)`. No `or [trial]` fallback. Delete `Retry` and the `earlier_classes` method.
- Earlier classes typed `list[str]` (earlier links are always failed); fixes the `list[str | None]` mismatch with `policy`.
- Ledger pass-through renamed to `retry_chain` (deleted wholesale in Phase 3).
- Test: store `retry_chain` returns root…self for chains of length 1 and 3.

## Phase 2: `TrialIdentity` value object
- Frozen dataclass in `trial_store`: `trial_number`, `optuna_trial_number`, `params`, `retry_of`.
- `add_rendered(identity, *, study_name, seed, spec_hash, job_name, config_hash, model_version)`; `add_render_failed(identity, *, ..., failure_reason)`.
- Ledger: `record_rendered(identity, *, job_name, config_hash, model_version)`, `record_render_failed(identity, *, job_name, failure_reason)`, `record_failed`/`record_complete(trial_id, identity, ...)`.
- `RunningTrial(trial_id, identity, prepared, job_id)`; `reattach` builds identity from `TrialRecord`. `record_render_failure(identity, error)`.
- Update `tests/test_ledger.py` helpers.

## Phase 3: Read-only view on the ledger
- `TrialReads` Protocol in `trial_store`: `trials`, `trial`, `scores`, `next_trial_number`, `count_complete`, `change_count`, `retry_chain`, `unretried_failures`.
- Ledger keeps the store private; exposes `ledger.reads: TrialReads`. Delete the 8 pass-throughs. Callers (`fit_loop`, `fit_status`, lifecycle, tests) use `ledger.reads.*`.
- `tests/test_ledger.py` raw-SQL rescore (`ledger.store.connection`) uses its own `TrialStore` handle.
- Ledger docstring: drop "Minimiser methods are looked up at call time…"; say only the ledger writes.
- Update `plans/trial-lifecycle.md` line 11 (reads view, not pass-throughs).
