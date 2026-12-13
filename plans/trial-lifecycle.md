# Plan: Trial lifecycle

> Source PRD: [#32 PRD: Trial lifecycle](https://github.com/gavdoubleu/june_fit/issues/32). Builds on #24, #25. Terms as in `CONTEXT.md`.

## Architectural decisions

These apply to every phase:

- **Branch:** `trial-lifecycle`. One commit per phase. The suite is green after each one. The glossary (story 29) is already committed.
- **Package:** `june_fit.trial_lifecycle` has a ledger module (`TrialLedger`), a lifecycle module (`TrialLifecycle`) and the pure retry policy. FitLoop imports only the lifecycle.
- **TrialLedger:** the only writer of the Trial database and the Study. It wraps a `TrialStore` and a `Minimiser`, which are passed in. Each `record_*` returns only after both stores are written. The Study is written first at ask, and the database first when a Trial ends. It keeps the store private and hands out a read-only `TrialReads` view as `ledger.reads`, through which FitLoop reads `count_complete` and `change_count`. Study recovery (`sync_study`) needs no backend and no disk, so #29 can reuse it.
- **TrialLifecycle:** constructed with the spec, a ledger, an `ExecutionBackend`, a `prepare` callable (the Trial-frame prepare by default) and a reporter. Its operations are start (no arguments), `poll_trial` (running Trial; polls its job, returns `None` while it runs, else records it and returns its end), and recover (returns the running Trials; reports the resume line with pending Retries). FitLoop takes no backend.
- **Trial end:** Trial id, Trial number, failure class, failure reason, `is_first_trial`, and log files (stderr, stdout; empty when no job was submitted). No Retry. FitLoop builds its fatal messages from these alone.
- **Running Trial:** unchanged: id, Optuna number, values, prepared Trial, job id.
- **Retry policy:** two pure functions. `recorded_class(collected, earlier)`: a timeout with a timeout earlier in its chain becomes Model; anything else is unchanged. `retry_due(recorded, earlier, max_retries)`: timeout yes; infrastructure while fewer than `max_retries` earlier; Model never. Finishing a Trial calls only the first, and working out pending Retries calls only the second.
- **Pending Retries:** not stored. They are failed Trials with no Retry yet and a Retry due, oldest `ended_at` first. They are worked out from the database on every start.
- **FitLoop keeps:** the main loop, when to poll, slots (Trial 1 alone), the `n_trials` and `max_hours` budgets, the failure streak, the circuit breaker, the first-Trial abort, Ctrl-C detach and drain, and the Status snapshot. Target size about 150 lines.
- **Unchanged:** the Trial-dir layout and built-ins, the backend seam (`ExecutionBackend` protocol), the database schema, `cancelled` handling, and user-visible output and behaviour (the order of Retries apart).
- **Test rules:** check only external state (the database, the Study, the fake backend's job log). Never name private methods or patch internals.

---

## Phase 1: Extract TrialLedger

**User stories:** 2, 3, 4, 5, 27, 28

### What to build

Add the `trial_lifecycle` package with `TrialLedger`, and send every database and Study write in FitLoop through it: ask, record rendered, record submitted, record failed, record complete, record render failed, `sync_study`, and the retry-chain queries. FitLoop no longer touches `Minimiser`, and reads the store only through the ledger's pass-throughs. The ledger docstring gives the write order. The existing slow tests still patch `TrialStore` and `Minimiser` methods, so they still act as the safety net.

### Acceptance criteria

- [ ] Only the ledger writes to `TrialStore` and `Minimiser`. A grep finds no other writer outside tests.
- [ ] `sync_study` fails WAITING trials, tells orphaned asks FAIL, and tells final Trials again with the loss first recorded.
- [ ] The full existing suite passes without changes.

---

## Phase 2: Ledger repair tests

**User stories:** 3, 4, 5, 23, 28

### What to build

Fast ledger tests with a temporary SQLite database and a real Optuna journal. There is one test per Study-repair rule, each built from a single bad state: an ask with no row, a WAITING trial, and a final Trial still RUNNING in Optuna. Record-method tests check that both stores are written and in the agreed order.

### Acceptance criteria

- [ ] Each repair rule has one test that starts from one bad state and checks the database and Study agree afterwards.
- [ ] The replayed tell uses the loss first recorded.
- [ ] Every `record_*` method has a test showing both stores are written, Study first at ask and database first at end.
- [ ] The tests use no backend and no Trial dirs, and run in well under a second each.

---

## Phase 3: Split the retry policy

**User stories:** 12, 13, 24 (part)

### What to build

Replace the combined `retry_policy` with the two pure functions in the `trial_lifecycle` package. FitLoop's finish path calls `recorded_class`, and its retry decision on resume calls `retry_due`. The old policy unit tests are split between the two functions with the same cases. The "timed out again" reason is built at the point where the class becomes Model.

### Acceptance criteria

- [ ] `retry_policy` is gone, and the Trial frame keeps only collect.
- [ ] No failure class passes through the policy twice on any path.
- [ ] The split policy tests cover: Infrastructure up to `max_retries`, a timeout retried once, a second timeout becoming Model, and Model never retried.
- [ ] The full suite passes.

---

## Phase 4: Extract TrialLifecycle

**User stories:** 6, 7, 8, 10, 19, 27

### What to build

Move start, finish and recover out of FitLoop into `TrialLifecycle`. Recover removes unrecorded Trial dirs, calls `sync_study`, adopts each rendered Trial by its job name or else submits it, re-polls submitted Trials, and returns the running ones. FitLoop builds the lifecycle and calls it. The retry queue can stay as it is for this phase. Every recovery step is reported as before. Only the Ctrl-C tests that patch FitLoop methods may need updating.

### Acceptance criteria

- [ ] FitLoop has no code that prepares, submits, collects, reconciles or reattaches.
- [ ] A restart still removes unrecorded dirs, adopts or submits rendered Trials, and re-polls submitted ones, with the same report lines.
- [ ] Trial 1 still runs at the initial values after a crash before it was recorded.
- [ ] The full suite passes.

---

## Phase 5: Work out pending Retries from the database

**User stories:** 11, 15, 16

### What to build

Remove the in-memory retry queue and the retry step on resume. On each call, start works out the oldest pending Retry from the database with `retry_due`, then falls back to Trial 1 at the initial values or a new ask. A Retry that was due at a crash runs after restart without any rebuild step. Retries now run in `ended_at` order.

### Acceptance criteria

- [ ] There is no stored retry state anywhere. Pending Retries are always computed.
- [ ] Pending Retries run before new asks, oldest failure first.
- [ ] A Retry due at a crash runs exactly once after restart.
- [ ] The full suite passes.

---

## Phase 6: One path for every failure

**User stories:** 14, 17

### What to build

A render failure is recorded through the ledger as a Model failure and told FAIL, the same as any other failure. Start returns an end for it, not a running Trial. The end of a Trial now carries `is_first_trial`, which is true for Trial 1 and any Retry of it. FitLoop's first-Trial abort reads this flag, and the separate first-Trial detection is deleted.

### Acceptance criteria

- [ ] A render failure leaves a Model-failure row, a FAIL in the Study, and no Trial dir.
- [ ] A Model failure of a Retry of Trial 1 aborts the fit.
- [ ] FitLoop does no first-Trial detection of its own.
- [ ] The full suite passes.

---

## Phase 7: Fake backend and lifecycle tests

**User stories:** 9, 24

### What to build

An in-memory `ExecutionBackend` in the backend tests module. Its jobs finish when told to, with a chosen `JobState` (including `UNKNOWN`), and it logs every submission. Lifecycle tests use it with a fake preparer and a real ledger. They cover classification of each `JobState`, Infrastructure retries up to `max_retries`, a timeout retried once and then recorded as Model with the "timed out again" reason, Model never retried, a render failure, pending Retries worked out by a freshly built lifecycle, the first-Trial flag, a job that finished while the fitter was down, and a job the backend forgot (decided from its result file).

### Acceptance criteria

- [ ] Other test modules can import the fake backend.
- [ ] Every case above has a fast test that checks only the database, the Study and the job log.
- [ ] No test swaps the backend factory or patches internals.

---

## Phase 8: Crash at every point

**User stories:** 1, 2, 20, 21, 22

### What to build

Generic proxies around the store, the minimiser, the backend and the preparer raise a simulated crash on their Nth call, whatever the method. For every N up to the total number of calls in a small fit, the test crashes, builds a fresh ledger and lifecycle on the same files, recovers, finishes the fit, and asserts a clean resume.

### Acceptance criteria

- [ ] N runs over every call; the total is counted from a clean run, not hard-coded.
- [ ] Each case asserts: every job ran exactly once, the database and Study agree, nothing is left RUNNING, and Trial 1 has the initial values.
- [ ] The test names no method, and survives moving or renaming code.
- [ ] The whole sweep runs in seconds.

---

## Phase 9: FitLoop tests with a fake lifecycle

**User stories:** 18, 25, 26

### What to build

FitLoop tests that drive a fake lifecycle. They cover the circuit breaker, the first-Trial abort, Trial 1 running alone, the `n_trials` and `max_hours` budgets, drain, and no ask or submit after Ctrl-C. SIGINT is raised from inside the fake's start or finish, not by patching FitLoop methods. Rewrite the existing Ctrl-C tests to match. The end-to-end Ctrl-C tests stay on real processes.

### Acceptance criteria

- [ ] Each scheduling behaviour above has a fast test against the fake lifecycle.
- [ ] No test patches a FitLoop method.
- [ ] These end-to-end tests still pass on real processes: Ctrl-C detaches and the restart collects; Ctrl-C after a failed first Trial reports the failure.
- [ ] FitLoop is about 150 lines.

---

## Phase 10: Delete the replaced slow tests

**User stories:** 20, 26

### What to build

Delete the slow tests that phases 2, 7, 8 and 9 replace:

- the hand-picked crash-point tests
- the first-Trial crash points
- the retry enqueue/ask crash
- a Retry pending at the crash
- the replayed tell
- the job finished while the fitter was down, and the job the backend forgot (as slow tests)
- the classification and retry tests that swap the backend factory

Keep the end-to-end tests for the killed fitter and Ctrl-C, and the lock and spec-hash tests.

### Acceptance criteria

- [ ] Every deleted test has a named fast replacement from an earlier phase.
- [ ] Kept: killed fitter restarts cleanly, Ctrl-C detach and restart collects, Ctrl-C after a failed first Trial, and the lock and spec-hash tests.
- [ ] No remaining test monkeypatches a private method or the backend factory.
- [ ] The full suite passes, and runs noticeably faster than before.
