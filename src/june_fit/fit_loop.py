"""FitLoop: keep up to max_concurrent Trials running until n_trials are complete or max_hours pass.

Each Trial is asked, prepared, submitted, polled, collected and told; the Trial database is
written before Optuna is told. Trial 1 (the smoke run of the initial values) runs alone; once
one Trial is complete, a slot is refilled as soon as any Trial finishes. A failed Trial is told
FAIL; trial_frame.retry_policy decides whether it is retried, as a new row with the same params
and retry_of set. A Trial whose configs fail to render for its values is a Model failure with
no job or trial dir. No Trial is submitted beyond the budget: complete plus running never exceeds
n_trials, and none is submitted after max_hours (counted from this fitter's start). When a budget
or a fatal failure stops submission, running Trials are drained, never cancelled.

On start, reconcile() repairs whatever a crash, kill or Ctrl-C left behind (database first, then
Optuna, so the database is always at least as far on): an Optuna trial asked but never recorded
is told FAIL; a final Trial not yet told is told again; a rendered Trial is adopted by its job
name or submitted; a submitted one is polled again; and pending retries are queued again.
max_hours and the breaker's failure streak count afresh in each fitter run.

The fitter publishes trial_root/status.json (fit_status) whenever the database or its failure
streak changes, since `status` cannot open the database while this fitter holds it.

Ctrl-C (SIGINT) detaches: it is noticed between steps, never mid-write; no Trial is asked or
submitted after it, and the fitter exits leaving its jobs running for the next `fit` to collect.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from june_fit import fit_status, renderer, trial_frame
from june_fit.backends import STDERR_FILE, STDOUT_FILE, ExecutionBackend, JobStatus, LocalBackend
from june_fit.fit_spec import FitSpec
from june_fit.minimiser import Minimiser
from june_fit.trial_frame import JOB_SCRIPT, PreparedTrial
from june_fit.trial_store import FINAL_STATES, FitLock, TrialRecord, TrialStore, now


class FitLoopError(Exception):
    pass


class Detached(Exception):
    """Ctrl-C: the fitter stopped, leaving its running Trials' jobs to be collected on restart."""

    def __init__(self, left_running: int):
        self.left_running = left_running
        super().__init__(f"detached: {left_running} Trial(s) left running; run fit again to collect them")


class FirstTrialFailed(FitLoopError):
    """The first Trial, the smoke run of the initial values, was a Model failure."""


class CircuitBreakerTripped(FitLoopError):
    """Too many failures in a row: submitting stopped so a systemic fault doesn't burn the allocation."""


@dataclass(frozen=True)
class Retry:
    """A failed Trial to run again with the same params."""

    values: dict[str, Any]
    retry_of: int


@dataclass(frozen=True)
class TrialEnd:
    """How one Trial ended: complete, or failed with its recorded class and maybe a Retry."""

    trial_id: int
    failure_class: str | None = None
    retry: Retry | None = None

    @property
    def complete(self) -> bool:
        return self.failure_class is None


@dataclass(frozen=True)
class RunningTrial:
    """A submitted Trial whose job has not been collected yet."""

    trial_id: int
    optuna_trial_number: int
    values: dict[str, Any]
    prepared: PreparedTrial
    job_id: str


@dataclass(frozen=True)
class FitSummary:
    complete: int
    failed: int


def make_backend(spec: FitSpec) -> ExecutionBackend:
    if spec.execution.backend == "local":
        return LocalBackend(spec.trial_root)
    raise FitLoopError(f"unsupported execution backend {spec.execution.backend!r}")


class FitLoop:
    def __init__(self, spec: FitSpec, store: TrialStore, report: Callable[[str], None]):
        self.spec = spec
        self.store = store
        self.report = report
        self.study_name = spec.name
        self.evaluator = trial_frame.evaluator_id(spec)
        self.spec_hash = spec.spec_hash()
        store.ensure_study(self.study_name, self.spec_hash)
        self.backend = make_backend(spec)
        self.minimiser = Minimiser(spec, self.study_name)
        self.running: list[RunningTrial] = []
        self.retries: deque[Retry] = deque()
        self.failed = 0
        self.failures_in_a_row = 0
        self.fatal: FitLoopError | None = None
        max_hours = spec.minimiser.max_hours
        self.deadline = None if max_hours is None else time.monotonic() + max_hours * 3600
        self.out_of_time = False
        self.owner = f"{socket.gethostname()}:{os.getpid()}"
        self.started_at = now()
        self.published: tuple[int, int] | None = None
        self.interrupted = threading.Event()

    def run(self) -> FitSummary:
        try:
            with interrupt_flag(self.interrupted):
                self.reconcile()
                self.publish_status()
                while True:
                    self.fill_slots()
                    self.publish_status()
                    if self.interrupted.is_set():
                        if self.running or self.fatal is None:
                            raise Detached(len(self.running))
                        break  # nothing left running: report the fatal error, not a detach
                    if not self.running:
                        break
                    if not self.interrupted.wait(self.spec.execution.poll_interval):
                        self.collect_finished()
                        self.publish_status()
        finally:
            try:
                self.publish_status(force=True)
            except Exception as error:  # never hide the exception that ended the run
                self.report(f"could not write the final status snapshot: {error}")
        if self.fatal is not None:
            raise self.fatal
        return FitSummary(self.store.count_complete(), self.failed)

    def publish_status(self, force: bool = False) -> None:
        """Rewrite the status snapshot if the database or the failure streak moved since the last one."""
        state = (self.store.change_count(), self.failures_in_a_row)
        if force or state != self.published:
            fitter = fit_status.fitter_run(self.owner, self.started_at, self.failures_in_a_row)
            fit_status.write_snapshot(self.spec.trial_root, self.store, fitter)
            self.published = state

    def reconcile(self) -> None:
        """Bring the database, Optuna and the backend back into step after a restart."""
        trials = self.store.trials()
        self.remove_unrecorded_trial_dirs(trials)
        for optuna_trial_number in self.minimiser.fail_waiting():
            self.report(f"resume: Optuna trial {optuna_trial_number} was enqueued but never asked; told FAIL")
        unfinished = self.minimiser.running_numbers()
        recorded = {trial.optuna_trial_number for trial in trials}
        for optuna_trial_number in sorted(unfinished - recorded):
            self.minimiser.tell(optuna_trial_number, None)
            self.report(f"resume: Optuna trial {optuna_trial_number} was asked but never recorded; told FAIL")
        for trial in trials:
            if trial.state in FINAL_STATES:
                if trial.optuna_trial_number in unfinished:
                    loss = self.store.told_loss(trial.id) if trial.state == "complete" else None
                    self.minimiser.tell(trial.optuna_trial_number, loss)
                    self.report(f"resume: trial {trial.trial_number} was {trial.state} but not told; told again")
                if trial.state == "failed" and self.should_retry(trial):
                    self.retries.append(Retry(trial.params, trial.id))
            else:
                self.running.append(self.reattach(trial))
        if self.running or self.retries:
            self.report(
                f"resume: re-attached {len(self.running)} running Trial(s), {len(self.retries)} retry(ies) pending"
            )

    def remove_unrecorded_trial_dirs(self, trials: list[TrialRecord]) -> None:
        """A trial dir past the last recorded Trial was rendered just before a crash; no job ran from it."""
        last_number = max((trial.trial_number for trial in trials), default=0)
        trial_number = last_number + 1
        while (trial_dir := trial_frame.trial_dir_for(self.spec, trial_number)).exists():
            shutil.rmtree(trial_dir)
            self.report(f"resume: removed {trial_dir.name}, rendered but never recorded")
            trial_number += 1

    def should_retry(self, trial: TrialRecord) -> bool:
        """Whether a failed Trial still awaits the retry the policy gave it."""
        if self.store.is_retried(trial.id):
            return False
        earlier_classes = [earlier.failure_class for earlier in self.store.retried_trials(trial.id)]
        _, retry = trial_frame.retry_policy(trial.failure_class, earlier_classes, self.spec.max_retries)
        return retry

    def reattach(self, trial: TrialRecord) -> RunningTrial:
        """A Trial left rendered or submitted: adopt its job by name, or submit it if it never was."""
        trial_dir = trial_frame.trial_dir_for(self.spec, trial.trial_number)
        prepared = PreparedTrial(trial_dir, trial_dir / JOB_SCRIPT, trial.job_name, trial.config_hash, trial.model_version)
        job_id = trial.job_id
        if trial.state == "rendered":
            job_id = self.backend.find_by_name(trial.job_name)
            if job_id is None:
                job_id = self.backend.submit(prepared.job_script, prepared.job_name)
                self.report(f"resume: trial {trial.trial_number} was rendered but not submitted; submitted")
            else:
                self.report(f"resume: trial {trial.trial_number} was submitted but not recorded; adopted job {job_id}")
            self.store.mark_submitted(trial.id, job_id)
        return RunningTrial(trial.id, trial.optuna_trial_number, trial.params, prepared, job_id)

    def slots(self) -> int:
        """Trial 1 runs alone, so a broken setup costs one run; then max_concurrent."""
        return self.spec.execution.max_concurrent if self.store.count_complete() else 1

    def may_submit(self) -> bool:
        return (
            self.fatal is None
            and not self.interrupted.is_set()
            and not self.time_is_up()
            and len(self.running) < self.slots()
            and self.store.count_complete() + len(self.running) < self.spec.minimiser.n_trials
        )

    def time_is_up(self) -> bool:
        if not self.out_of_time and self.deadline is not None and time.monotonic() >= self.deadline:
            self.out_of_time = True
            self.report(f"max_hours reached; stopped submitting, draining {len(self.running)} running Trial(s)")
        return self.out_of_time

    def fill_slots(self) -> None:
        while self.may_submit():
            started = self.start_trial(self.retries.popleft() if self.retries else None)
            if isinstance(started, TrialEnd):
                self.handle_end(started)
            else:
                self.running.append(started)

    def collect_finished(self) -> None:
        for running in list(self.running):
            status = self.backend.poll(running.job_id)
            if status.state.finished:
                self.running.remove(running)
                self.handle_end(self.finish_trial(running, status))

    def handle_end(self, end: TrialEnd) -> None:
        if end.retry is not None:
            self.retries.append(end.retry)
        if end.complete:
            self.failures_in_a_row = 0
            return
        self.failed += 1
        self.failures_in_a_row += 1
        if self.fatal is None:
            self.fatal = self.fatal_failure(end)
            if self.fatal is not None and self.running:
                self.report(f"stopped submitting; draining {len(self.running)} running Trial(s)")

    def fatal_failure(self, end: TrialEnd) -> FitLoopError | None:
        """The error that ends the fit, if any: a Model failure of the first Trial, or a breaker trip."""
        trial = self.store.trial(end.trial_id)
        if end.failure_class == trial_frame.MODEL_FAILURE and is_first_trial(self.store, end.trial_id):
            trial_dir = trial_frame.trial_dir_for(self.spec, trial.trial_number)
            logs = f" See {trial_dir / STDERR_FILE} and {trial_dir / STDOUT_FILE}" if trial.job_id else ""
            return FirstTrialFailed(
                f"first Trial (initial values) failed, so the setup is broken; stopping. {trial.failure_reason}.{logs}"
            )
        if self.failures_in_a_row >= self.spec.circuit_breaker:
            return CircuitBreakerTripped(
                f"circuit breaker tripped after {self.failures_in_a_row} failures in a row; stopped submitting. "
                f"Last: trial {trial.trial_number}, {trial.failure_class} failure: {trial.failure_reason}"
            )
        return None

    def start_trial(self, retry: Retry | None) -> RunningTrial | TrialEnd:
        """Ask, prepare and submit one Trial. Trial 1 is the initial values, decided by the database not Optuna.

        If its configs fail to render (e.g. a template divides by zero at these values), the Trial is
        recorded as a Model failure with no job, told FAIL, and its end returned instead.
        """
        trial_number = self.store.next_trial_number()
        if retry is not None:
            fixed_values = retry.values
        elif trial_number == 1:
            fixed_values = self.spec.initial_values()
        else:
            fixed_values = None
        optuna_trial_number, values = self.minimiser.ask(fixed_values)
        try:
            prepared = trial_frame.prepare(self.spec, trial_number, values, self.evaluator)
        except renderer.RenderError as error:
            return self.record_render_failure(trial_number, optuna_trial_number, values, retry, error)
        trial_id = self.store.add_rendered(
            trial_number,
            optuna_trial_number,
            self.study_name,
            values,
            self.spec.seed,
            prepared.job_name,
            prepared.config_hash,
            self.spec_hash,
            prepared.model_version,
            retry.retry_of if retry else None,
        )
        job_id = self.backend.submit(prepared.job_script, prepared.job_name)
        self.store.mark_submitted(trial_id, job_id)
        return RunningTrial(trial_id, optuna_trial_number, values, prepared, job_id)

    def record_render_failure(
        self,
        trial_number: int,
        optuna_trial_number: int,
        values: dict[str, Any],
        retry: Retry | None,
        error: renderer.RenderError,
    ) -> TrialEnd:
        """Record and tell a Trial whose configs failed to render; prepare left no trial dir behind."""
        failure_reason = f"render failed: {error}"
        trial_id = self.store.add_render_failed(
            trial_number,
            optuna_trial_number,
            self.study_name,
            values,
            self.spec.seed,
            trial_frame.job_name(self.spec, trial_number),
            self.spec_hash,
            failure_reason,
            retry.retry_of if retry else None,
        )
        self.minimiser.tell(optuna_trial_number, None)
        trial_name = trial_frame.trial_dir_for(self.spec, trial_number).name
        self.report(f"{trial_name}: {trial_frame.MODEL_FAILURE} failure: {failure_reason}")
        return TrialEnd(trial_id, trial_frame.MODEL_FAILURE)

    def finish_trial(self, running: RunningTrial, status: JobStatus) -> TrialEnd:
        """Collect and tell one finished Trial."""
        prepared = running.prepared
        outcome = trial_frame.collect(prepared.trial_dir, status)
        if outcome.result is None:
            earlier_classes = [earlier.failure_class for earlier in self.store.retried_trials(running.trial_id)]
            failure_class, should_retry = trial_frame.retry_policy(
                outcome.failure_class, earlier_classes, self.spec.max_retries
            )
            failure_reason = outcome.failure_reason
            if outcome.failure_class == trial_frame.TIMEOUT_FAILURE and failure_class == trial_frame.MODEL_FAILURE:
                failure_reason = f"timed out again after one retry ({failure_reason})"
            self.store.mark_failed(running.trial_id, failure_class, failure_reason)
            self.minimiser.tell(running.optuna_trial_number, None)
            retry_note = ", retrying with the same params" if should_retry else ""
            self.report(f"{prepared.trial_dir.name}: {failure_class} failure: {failure_reason}{retry_note}")
            retry = Retry(running.values, running.trial_id) if should_retry else None
            return TrialEnd(running.trial_id, failure_class, retry)
        result = outcome.result
        self.store.mark_complete(running.trial_id, self.evaluator, result.loss, result.status, result.terms)
        self.minimiser.tell(running.optuna_trial_number, result.loss)
        self.report(f"{prepared.trial_dir.name}: loss {result.loss:.6g}")
        return TrialEnd(running.trial_id)


def run_fit(spec: FitSpec, report: Callable[[str], None] = print) -> FitSummary:
    if spec.minimiser.n_trials is None:
        raise FitLoopError("minimiser.n_trials must be set to run a fit")
    with FitLock(spec.trial_root, report), TrialStore(spec.trial_root) as store:
        return FitLoop(spec, store, report).run()


@contextmanager
def interrupt_flag(interrupted: threading.Event) -> Iterator[threading.Event]:
    """Turn SIGINT into an Event the loop checks between steps, so a write is never cut short."""
    previous = signal.signal(signal.SIGINT, lambda signal_number, frame: interrupted.set())
    try:
        yield interrupted
    finally:
        signal.signal(signal.SIGINT, previous)


def is_first_trial(store: TrialStore, trial_id: int) -> bool:
    """True for Trial 1 and any retry of it."""
    original = (store.retried_trials(trial_id) or [store.trial(trial_id)])[0]
    return original.trial_number == 1
