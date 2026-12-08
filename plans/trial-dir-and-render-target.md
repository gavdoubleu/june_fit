# Plan: Trial dir and render targets

> Source: `/improve-codebase-architecture` review 2026-12-08 (top candidate plus the render-entry-point candidate), grilled into the decisions below. Builds on #32 (`1b79b89`). Terms as in `CONTEXT.md` (**Trial dir**, **Replay** added). Seam decision: `docs/adr/0001-trial-dir-owns-job-file-paths.md`.

## Architectural decisions

Apply to every phase:

- **Branch:** `trial-dir`. One commit per phase; fast suite green after each.
- **`trial_dir.py`:** frozen `TrialDir(path)`; `TrialDir.of(spec, trial_number)` gives `trial_root / trial-NNNN`. Sole owner of filenames: `name`, `config_dir`, `job_script`, `manifest`, `result`, `exit_codes`, `stdout`, `stderr`, `log_files` (stderr, stdout), `job_files()`. Plus `unrecorded_after(spec, last_number) -> Iterator[TrialDir]`: existing dirs, contiguous from `last_number + 1`. Imports only `fit_spec` and `backends.JobFiles`. A `TrialDir` is a value; it need not exist on disk.
- **Backend seam:** `JobFiles(script, stdout, stderr, exit_codes)` in `backends.py`; `submit(job_files, job_name)`. Backends honour the paths given (ADR 0001); `backends` never imports `trial_dir` and builds no Trial-dir filename. `read_exit_codes(path)` stays in `backends`.
- **`job_name`:** stays in `trial_frame`; job identity, not layout.
- **`PreparedTrial`:** `(trial_dir: TrialDir, job_name, config_hash, model_version)`; job script via `trial_dir.job_script`.
- **`RenderTarget(out_dir, builtins, fit_owned)`** in `renderer.py`, frozen, built only by its constructors:
  - `trial(spec, trial_dir: TrialDir)`: out `config_dir`, fit-owned.
  - `validate(spec, scratch)`: out `scratch/config`, `trial_id` `"validate"`, fit-owned.
  - `by_hand(spec, out_dir)`: `trial_dir` = `config_dir` = out dir, `trial_id` `"render"`, spec seed.
  - `replay(spec, trial: TrialRecord, out_dir)`: as `by_hand` but the Trial's seed and `TrialDir.of(spec, n).name`; raises `RenderError` on spec-hash mismatch (message unchanged).
  - `render(spec, values, target)`. `renderer` may import `trial_store` (stdlib only: no cycle, no Optuna).
- **Unchanged:** on-disk layout and names, `manifest.json`, `job.sh` behaviour, `result.json` and `exit_codes.json` contracts, built-in names and values, Trial database schema, user-visible output. Dirs and LocalBackend registry records left by older fitter runs still recover.
- **Test rules:** external state only; no private methods, no patched internals. Tests outside `test_trial_dir.py` reach the layout only through `TrialDir`.
- **Out of scope (note, don't change):** failure classification (`LocalBackend.poll`'s "killed?" → FAILED branch is touched in phase 2 but its logic stays), state/failure-class enums, `FitView`/`best`.

---

## Phase 1: TrialDir

### What to build

Add `trial_dir.py` and `tests/test_trial_dir.py`. Move `JOB_SCRIPT`, `MANIFEST_FILE`, `RESULT_FILE` (from `trial_frame`) and `STDOUT_FILE`, `STDERR_FILE`, `EXIT_CODES_FILE` (from `backends`) into it as private detail; remove `trial_dir_for`. Switch over:

- `trial_frame`: `prepare`, `collect`, `job_script_text`, `PreparedTrial`.
- `lifecycle`: `start`, `record_render_failure` (name), `trial_end` (`log_files`), `reattach` (no hand-built paths), `remove_unrecorded_trial_dirs` (via `unrecorded_after`; removal and report stay).
- `loss.py`: `TrialDir(Path(trial_dir)).result`.
- `cli.render_trial`: `trial_id` from `TrialDir.of`.
- `backends`: `LocalBackend` still writes logs and reads exit codes beside `job.sh`, through private constants, so behaviour is identical. `submit` signature unchanged this phase.
- Tests: `test_lifecycle`, `test_fit_loop`, `test_loss`, `test_backends` drop the filename constants and `trial_dir_for`; use `TrialDir`.

### Acceptance criteria

- [ ] `test_trial_dir.py` pins `trial-0007`, `config/`, `job.sh`, `job.out`, `job.err`, `exit_codes.json`, `manifest.json`, `result.json`.
- [ ] `unrecorded_after` yields only contiguous existing dirs after the last recorded number; stops at the first gap.
- [ ] Grep: no Trial-dir filename literal or constant outside `trial_dir.py`, `backends.py` (temporary) and `test_trial_dir.py`.
- [ ] `lifecycle.py` imports no filename constant and builds no path with `/`.
- [ ] Full fast suite green; slow SEIR recovery test unchanged.

---

## Phase 2: JobFiles seam

### What to build

`JobFiles` in `backends.py`; `ExecutionBackend.submit(job_files, job_name)`. `LocalBackend.submit` opens the given stdout/stderr and adds `exit_codes` to its registry record; `poll` reads exit codes from the record's path, falling back to `job_dir/exit_codes.json` for records with no such key. `read_exit_codes` takes a file path. Remove the backend's private filename constants. Lifecycle passes `prepared.trial_dir.job_files()` (`start`, `reattach`). Update the fakes in `test_backends` and `test_fit_loop`.

### Acceptance criteria

- [ ] `backends.py` contains no Trial-dir filename.
- [ ] Test: `LocalBackend` writes logs and reads exit codes at paths outside the job script's dir (the SLURM case).
- [ ] Test: a registry record with no `exit_codes` key (older fitter run) still polls to the right state.
- [ ] `TrialEnd.log_files` and the first-Trial failure message name the files the backend actually wrote.
- [ ] "killed?" branch logic unchanged.
- [ ] Full fast suite green.

---

## Phase 3: RenderTarget

### What to build

`RenderTarget` and its four constructors in `renderer.py`; `render(spec, values, target)`. Spec-hash guard moves from `cli.render_trial` into `replay`. `prepare` builds `RenderTarget.trial` once and passes `target.builtins` to `job_script_text`. `cli.validate`, hand render, `render --trial` and `apply-best` each call one constructor; `hand_builtins` and `render_trial` go. Render tests (`test_render`, `test_render_checks`, `test_apply_best`) use the constructors.

### Acceptance criteria

- [ ] No caller of `render` builds a built-ins dict or chooses `fit_owned`.
- [ ] Test per constructor: built-in names and values exactly as in the `RenderTarget` decision above.
- [ ] Test: `RenderTarget.replay` refuses a Trial with a different spec hash, without the CLI; a Trial with no spec hash recorded is allowed.
- [ ] `status` still imports no Optuna; CLI render paths need no running fitter.
- [ ] CLI output unchanged; full fast suite green.

---

## Unresolved questions

None.
