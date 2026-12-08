# Plan: one Evaluator module

Mission: `/tmp/june_fit_missions/mission-evaluator-module.md`. Glossary: `CONTEXT.md` (**Evaluator**, **Evaluator id**). ADR-0001 holds.

Decisions (user, 2026-12-08):
- New `src/june_fit/evaluator.py` owns evaluator identity + how evaluate becomes shell; one quoting helper there, used by `format_command` too.
- `trial_frame` keeps `evaluate_block` (exit-code wrapper), job/rescore scripts, `format_command`.
- `check_result_path`, `BUILT_INS` stay in `fit_spec`; `RenderTarget` keeps setting `result_path` (Trial-dir path, ADR-0001).
- Frozen `Evaluator` holds the `FitSpec`; id snapshotted at `Evaluator.of(spec)` (today's behaviour: one id per fit). Built once by lifecycle/rescorer, passed through.
- Drift guard (id changes mid-fit) is a follow-up: mission statement written after this plan lands.
- No ADR.

Constraints: existing ids unchanged; `result.json`, `exit_codes.json`, built-ins, schema, `--evaluator-id`, `manifest.json["evaluator_id"]`, output unchanged. Tests check external state only; no private names, no patching internals. One commit per phase; fast suite green after each.

## Phase 1: Pin today's ids (on current code)
- New `tests/test_evaluator.py`, golden 16-hex ids via `trial_frame.evaluator_id(spec)`, `tmp_path` spec, fixed run_vars (no absolute paths), fixed script bytes:
  - script under workdir (`python evaluate.py --out {result_path}`)
  - run_var needing quoting (`"a b"`)
  - interpreter passed over: workdir `.venv/bin/python` symlink to native binary outside workdir, then script
  - no script found (only `/usr/bin/env`-style paths, placeholders)
- Hex values taken from current code, written as literals.

## Phase 2: Add `evaluator.py`; move tests
- `evaluator.py`:
  - `quote_values(variables) -> dict[str, str]` (shlex-quoted str values).
  - `Evaluator` frozen dataclass: `spec: FitSpec`, `id: str`. `Evaluator.of(spec)` computes id (same recipe: sha256 of command with run_vars filled, built-ins kept as `{name}`, + `b"\0"` + script bytes; first 16 hex).
  - `.script -> Path | None`; `.command(builtins) -> str` (run_vars + built-ins filled via `quote_values`).
  - Move `NATIVE_EXECUTABLE_MAGICS`, `SHELL_REDIRECTS`, script detection, native-executable check; placeholder-keeping fill becomes module-internal.
  - Docstring of `evaluator_id` moves to `Evaluator` / `.of`.
- `trial_frame.format_command` uses `evaluator.quote_values`. Delete `evaluator_id`, `fill_run_vars`, `_KeepPlaceholders`, `evaluator_script`, `is_native_executable`, constants from `trial_frame`; module docstring back to Trial-dir prep + result reading.
- Golden tests switch to `Evaluator.of(spec).id`. Move id/script-detection tests from `tests/test_trial_frame.py` to `tests/test_evaluator.py`, via `.id`, `.script`, `.command` only.
- Callers temporarily use `Evaluator.of(spec).id` where they called `evaluator_id(spec)` (cli, lifecycle, rescore).

## Phase 3: Pass the Evaluator through
- `trial_frame.prepare(spec, trial_number, values, evaluator: Evaluator)`; manifest writes `evaluator.id`.
- `job_script_text(spec, trial_dir, builtins, evaluator)`, `rescore_script_text(spec, rescore_dir, builtins, evaluator)`, `evaluate_block(evaluator, variables)` uses `evaluator.command(builtins)`.
- `prepare_rescore(spec, trial, evaluator: Evaluator)`; rescore dir/job name via `evaluator.id`.
- `TrialLifecycle`: `self.evaluator = Evaluator.of(spec)`; ledger gets `self.evaluator.id`. `Prepare` type alias takes `Evaluator`; update fake prepares in tests.
- `Rescorer` takes `Evaluator`; `RescoreSummary.evaluator_id` unchanged. `run_rescore` builds it once.
- `cli.chosen_evaluator`: `Evaluator.of(spec).id`.

## Phase 4: Quoting-agreement test
- For one spec + built-ins (run_var and built-in needing quoting): evaluate line in written `job.sh` equals `Evaluator.of(spec).command(builtins)`; same for rescore `job.sh`.
- Golden ids still pass.

## Follow-up (not this plan)
- Mission statement: drift guard. Recompute id before preparing each Trial; on change, stop the fit with a message (restart to score under new id; rescore old Trials).

## Unresolved questions
- Phase 3 `job_script_text`/`rescore_script_text`: keep `spec` param beside `evaluator` (which holds it), or read `evaluator.spec`? Suggest keep `spec` (scripts are Trial-dir, not evaluator, concerns).
- `Evaluator.of` reads the script at construction: OK that `cli status`/`best` now fail the same way (missing script → id without script bytes, as today)? Behaviour unchanged; confirm no new error wanted.
