"""FitLoop: keep up to max_concurrent Trials running until n_trials are complete or max_hours pass.

TrialLifecycle starts, polls and recovers each Trial; FitLoop decides when to poll the running
ones and stops on a budget or a fatal failure. Budgets count the current Study's Trials only. The
Study's first Trial (the smoke run of the initial values) runs alone; once
one Trial is complete, a slot is refilled as soon as any Trial finishes. A failed Trial is told
FAIL; trial_lifecycle.policy decides whether it is retried, as a new row with the same params
and retry_of set. A Trial whose configs fail to render for its values is a Model failure with
no job or trial dir. No Trial is submitted beyond the budget: complete plus running never exceeds
n_trials, and none is submitted after max_hours (counted from this fitter's start). When a budget
or a fatal failure stops submission, running Trials are drained, never cancelled.

On start, resume() has TrialLifecycle.recover repair whatever a crash, kill or Ctrl-C left
behind. Pending Retries are not queued: TrialLifecycle.start works them out from the database. max_hours and the breaker's failure streak count afresh in each fitter run.

The fitter publishes trial_root/status.json (fit_status) whenever the database or its failure
streak changes, since `status` cannot open the database while this fitter holds it.

Ctrl-C (SIGINT) detaches: it is noticed between steps, never mid-write; no Trial is asked or
submitted after it, and the fitter exits leaving its jobs running for the next `fit` to collect.
"""

from __future__ import annotations

import os
import signal
import socket
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from june_fit import fit_status, trial_frame
from june_fit.backends import make_backend
from june_fit.fit_spec import FitSpec
from june_fit.trial_lifecycle.ledger import TrialLedger
from june_fit.trial_lifecycle.lifecycle import RunningTrial, TrialEnd, TrialLifecycle
from june_fit.trial_store import FitLock, TrialStore, now


class FitLoopError(Exception):
    pass


class Detached(Exception):
    """Ctrl-C: the fitter stopped, leaving its running Trials' jobs to be collected on restart."""

    def __init__(self, left_running: int):
        self.left_running = left_running
        super().__init__(f"detached: {left_running} Trial(s) left running; run fit again to collect them")


class FirstTrialFailed(FitLoopError):
    """The first Trial, the smoke run of the initial values, was a Model failure."""


class TrialDirBlocked(FitLoopError):
    """The next Trial's dir was already there, though no Trial is recorded for it."""


class CircuitBreakerTripped(FitLoopError):
    """Too many failures in a row: submitting stopped so a systemic fault doesn't burn the allocation."""


class EvaluatorChanged(FitLoopError):
    """The Evaluator changed during the fit: scores from before and after are not comparable."""

    def __init__(self, old_id: str, new_id: str):
        super().__init__(
            f"evaluator changed during the fit ({old_id} → {new_id}); stopped submitting. "
            "Resume to continue under the new evaluator; rescore to score earlier Trials under it."
        )


@dataclass(frozen=True)
class FitSummary:
    complete: int
    failed: int


class FitLoop:
    def __init__(
        self,
        spec: FitSpec,
        ledger: TrialLedger,
        lifecycle: TrialLifecycle,
        report: Callable[[str], None],
    ):
        self.spec = spec
        self.ledger = ledger
        self.lifecycle = lifecycle
        self.report = report
        self.running: list[RunningTrial] = []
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
                self.resume()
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
        return FitSummary(self.ledger.study_complete_count(), self.failed)

    def publish_status(self, force: bool = False) -> None:
        """Rewrite the status snapshot if the database or the failure streak moved since the last one."""
        state = (self.ledger.reads.change_count(), self.failures_in_a_row)
        if force or state != self.published:
            fitter = fit_status.fitter_run(self.owner, self.started_at, self.failures_in_a_row)
            fit_status.write_snapshot(self.spec.paths.trial_root, self.ledger, fitter)
            self.published = state

    def resume(self) -> None:
        """Recover what an earlier fitter left running."""
        self.running.extend(self.lifecycle.recover())

    def slots(self) -> int:
        """The Study's first Trial runs alone, so a broken setup costs one run; then max_concurrent."""
        return self.spec.execution.max_concurrent if self.ledger.study_complete_count() else 1

    def may_submit(self) -> bool:
        return (
            self.fatal is None
            and not self.interrupted.is_set()
            and not self.time_is_up()
            and len(self.running) < self.slots()
            and self.ledger.study_complete_count() + len(self.running) < self.spec.minimiser.n_trials
        )

    def time_is_up(self) -> bool:
        if not self.out_of_time and self.deadline is not None and time.monotonic() >= self.deadline:
            self.out_of_time = True
            self.report(f"max_hours reached; stopped submitting, draining {len(self.running)} running Trial(s)")
        return self.out_of_time

    def fill_slots(self) -> None:
        while self.may_submit():
            if (change := self.lifecycle.evaluator_change()) is not None:
                self.stop_submitting(EvaluatorChanged(*change))
                return
            try:
                started = self.lifecycle.start()
            except trial_frame.TrialDirExists as error:
                self.stop_submitting(TrialDirBlocked(str(error)))
                return
            if isinstance(started, TrialEnd):
                self.handle_end(started)
            else:
                self.running.append(started)

    def collect_finished(self) -> None:
        for running in list(self.running):
            end = self.lifecycle.poll_trial(running)
            if end is not None:
                self.running.remove(running)
                self.handle_end(end)

    def handle_end(self, end: TrialEnd) -> None:
        if end.evaluator_change is not None and self.fatal is None:
            self.stop_submitting(EvaluatorChanged(*end.evaluator_change))
        if end.complete:
            self.failures_in_a_row = 0
            return
        self.failed += 1
        self.failures_in_a_row += 1
        if self.fatal is None and (fatal := self.fatal_failure(end)) is not None:
            self.stop_submitting(fatal)

    def stop_submitting(self, fatal: FitLoopError) -> None:
        """Record the error that ends the fit; running Trials are drained before it is raised."""
        self.fatal = fatal
        if self.running:
            self.report(f"stopped submitting; draining {len(self.running)} running Trial(s)")

    def fatal_failure(self, end: TrialEnd) -> FitLoopError | None:
        """The error that ends the fit, if any: a Model failure of the first Trial, or a breaker trip."""
        if end.failure_class == trial_frame.MODEL_FAILURE and end.is_first_trial:
            logs = " See " + " and ".join(str(log_file) for log_file in end.log_files) if end.log_files else ""
            return FirstTrialFailed(
                f"first Trial (initial values) failed, so the setup is broken; stopping. {end.failure_reason}.{logs}"
            )
        if self.failures_in_a_row >= self.spec.circuit_breaker:
            return CircuitBreakerTripped(
                f"circuit breaker tripped after {self.failures_in_a_row} failures in a row; stopped submitting. "
                f"Last: trial {end.trial_number}, {end.failure_class} failure: {end.failure_reason}"
            )
        return None


def run_fit(spec: FitSpec, report: Callable[[str], None] = print, new_study: bool = False) -> FitSummary:
    """Resume the current Study (or start the first); with new_study, start a new seeded Study first."""
    if spec.minimiser.n_trials is None:
        raise FitLoopError("minimiser.n_trials must be set to run a fit")
    with FitLock(spec.paths.trial_root, report), TrialStore(spec.paths.trial_root) as store:
        ledger = TrialLedger.open_new_study(spec, store, report) if new_study else TrialLedger.open(spec, store)
        return FitLoop(spec, ledger, TrialLifecycle(spec, ledger, make_backend(spec), report), report).run()


@contextmanager
def interrupt_flag(interrupted: threading.Event) -> Iterator[threading.Event]:
    """Turn SIGINT into an Event the loop checks between steps, so a write is never cut short."""
    previous = signal.signal(signal.SIGINT, lambda signal_number, frame: interrupted.set())
    try:
        yield interrupted
    finally:
        signal.signal(signal.SIGINT, previous)
