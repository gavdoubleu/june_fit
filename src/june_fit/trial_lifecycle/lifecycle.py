"""TrialLifecycle: start, poll and recover Trials; FitLoop decides only when.

start asks, prepares and submits one Trial: the oldest pending Retry, else the Study's first Trial (its
smoke run) at the initial values (decided by the database, not Optuna), else a new ask. Every read that
decides what runs next is of the current Study only. Pending Retries are never stored: they
are worked out from the database on every start. A Trial whose configs fail to render for its values is a Model failure with no job or
trial dir, recorded and told FAIL like any other; start returns its end. Every end says whether it is
the first Trial (the Study's smoke run or a Retry of it), so FitLoop does no first-Trial detection. poll_trial polls
one Trial's job and, once it has finished, collects and records it. recover repairs whatever a crash, kill or
Ctrl-C left behind: trial dirs rendered but never recorded are removed, the Study is synced with the
database, a rendered Trial is adopted by its job name or submitted, and a submitted one is returned to
be polled again. Every write goes through TrialLedger, which sets the order of database and Study writes.
"""

from __future__ import annotations

import dataclasses
import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from june_fit import renderer, trial_frame
from june_fit.backends import ExecutionBackend
from june_fit.evaluator import Evaluator, recorded_evaluator_id
from june_fit.fit_spec import FitSpec
from june_fit.trial_dir import TrialDir, unrecorded_after
from june_fit.trial_frame import PreparedTrial
from june_fit.trial_lifecycle import policy
from june_fit.trial_lifecycle.ledger import TrialLedger
from june_fit.trial_store import FINAL_STATES, TrialIdentity, TrialRecord

Prepare = Callable[[FitSpec, int, dict[str, Any], Evaluator], PreparedTrial]


@dataclass(frozen=True)
class TrialEnd:
    """How one Trial ended: complete, or failed with its recorded class and reason.

    is_first_trial is true for the Study's first Trial (its smoke run) and any Retry of it. log_files are the job's stderr and stdout,
    or empty if no job was submitted. evaluator_change is (expected id, recorded id) when the job ran
    an Evaluator other than both the fit's and the one the Trial was prepared under (ADR-0002).
    """

    trial_id: int
    trial_number: int
    is_first_trial: bool
    log_files: tuple[Path, ...]
    failure_class: str | None = None
    failure_reason: str | None = None
    evaluator_change: tuple[str, str] | None = None

    @property
    def complete(self) -> bool:
        return self.failure_class is None


@dataclass(frozen=True)
class RunningTrial:
    """A submitted Trial whose job has not been collected yet.

    prepared_evaluator_id is the Evaluator id it was prepared under: this fit's for a Trial it started,
    the manifest's for a re-attached one (None if not recorded).
    """

    trial_id: int
    identity: TrialIdentity
    prepared: PreparedTrial
    job_id: str
    prepared_evaluator_id: str | None


class TrialLifecycle:
    def __init__(
        self,
        spec: FitSpec,
        ledger: TrialLedger,
        backend: ExecutionBackend,
        report: Callable[[str], None],
        prepare: Prepare = trial_frame.prepare,
    ):
        self.spec = spec
        self.ledger = ledger
        self.backend = backend
        self.report = report
        self.prepare = prepare
        self.evaluator = Evaluator.of(spec)

    def evaluator_change(self) -> tuple[str, str] | None:
        """(fit's id, current id) if the Evaluator changed since the fit started, else None."""
        current_id = Evaluator.of(self.spec).id
        return None if current_id == self.evaluator.id else (self.evaluator.id, current_id)

    def start(self) -> RunningTrial | TrialEnd:
        """Ask, prepare and submit one Trial; a render failure is recorded and its end returned instead."""
        retried = next(self.due_retries(), None)
        trial_number = self.ledger.reads.next_trial_number()
        if retried is not None:
            fixed_values = retried.params
        elif self.ledger.study_first_trial_number() is None:
            fixed_values = self.spec.initial_values()
        else:
            fixed_values = None
        optuna_trial_number, values = self.ledger.ask(fixed_values)
        identity = TrialIdentity(trial_number, optuna_trial_number, values, retried.id if retried else None)
        try:
            prepared = self.prepare(self.spec, trial_number, values, self.evaluator)
        except renderer.RenderError as error:
            return self.record_render_failure(identity, error)
        trial_id = self.ledger.record_rendered(
            identity,
            job_name=prepared.job_name,
            config_hash=prepared.config_hash,
            model_version=prepared.model_version,
        )
        job_id = self.backend.submit(prepared.trial_dir.job_files(), prepared.job_name)
        self.ledger.record_submitted(trial_id, job_id)
        return RunningTrial(trial_id, identity, prepared, job_id, self.evaluator.id)

    def record_render_failure(self, identity: TrialIdentity, error: renderer.RenderError) -> TrialEnd:
        """Record and tell a Trial whose configs failed to render; prepare left no trial dir behind."""
        failure_reason = f"render failed: {error}"
        trial_id = self.ledger.record_render_failed(
            identity,
            job_name=trial_frame.job_name(self.spec, identity.trial_number),
            failure_reason=failure_reason,
        )
        trial_name = TrialDir.of(self.spec, identity.trial_number).name
        self.report(f"{trial_name}: {trial_frame.MODEL_FAILURE} failure: {failure_reason}")
        return self.trial_end(self.ledger.reads.retry_chain(trial_id), trial_frame.MODEL_FAILURE, failure_reason)

    def poll_trial(self, running: RunningTrial) -> TrialEnd | None:
        """Poll one Trial's job; once it has finished, collect and record the Trial and return its end."""
        status = self.backend.poll(running.job_id)
        if not status.state.finished:
            return None
        prepared = running.prepared
        outcome = trial_frame.collect(prepared.trial_dir, status)
        chain = self.ledger.reads.retry_chain(running.trial_id)
        if outcome.result is None:
            earlier_classes = failure_classes(chain[:-1])
            recorded = policy.recorded_class(outcome, earlier_classes)
            failure_class, failure_reason = recorded.failure_class, recorded.failure_reason
            should_retry = policy.retry_due(failure_class, earlier_classes, self.spec.max_retries)
            self.ledger.record_failed(running.trial_id, running.identity, failure_class, failure_reason)
            retry_note = ", retrying with the same params" if should_retry else ""
            self.report(f"{prepared.trial_dir.name}: {failure_class} failure: {failure_reason}{retry_note}")
            return self.trial_end(chain, failure_class, failure_reason)
        result = outcome.result
        scored_id = recorded_evaluator_id(prepared.trial_dir) or self.evaluator.id
        self.ledger.record_complete(
            running.trial_id, running.identity, scored_id, result.loss, result.status, result.terms
        )
        self.report(f"{prepared.trial_dir.name}: loss {result.loss:.6g}")
        # A re-attached Trial that ran the Evaluator it was prepared under is no change this fit made.
        if scored_id in (self.evaluator.id, running.prepared_evaluator_id):
            return self.trial_end(chain)
        expected_id = running.prepared_evaluator_id or self.evaluator.id
        self.report(
            f"{prepared.trial_dir.name}: evaluator changed during the fit "
            f"({expected_id} → {scored_id}); scored under {scored_id}"
        )
        return dataclasses.replace(self.trial_end(chain), evaluator_change=(expected_id, scored_id))

    def trial_end(
        self, chain: list[TrialRecord], failure_class: str | None = None, failure_reason: str | None = None
    ) -> TrialEnd:
        """The end of the last Trial in chain; read before its end was recorded, so only its fixed fields are used."""
        trial = chain[-1]
        log_files = TrialDir.of(self.spec, trial.trial_number).log_files if trial.job_id else ()
        is_first_trial = chain[0].trial_number == self.ledger.study_first_trial_number()
        return TrialEnd(trial.id, trial.trial_number, is_first_trial, log_files, failure_class, failure_reason)

    def recover(self) -> list[RunningTrial]:
        """Bring the database, the Study and the backend back into step; return the Trials still running.

        Reports last how many Trials it re-attached and how many Retries are pending.
        """
        self.remove_unrecorded_trial_dirs(self.ledger.reads.trials())
        for repair in self.ledger.sync_study():
            self.report(repair)
        trials = self.ledger.study_trials()
        running = [self.reattach(trial) for trial in trials if trial.state not in FINAL_STATES]
        self.report_evaluator_change_since(trials)
        pending = sum(1 for _ in self.due_retries())
        if running or pending:
            self.report(f"resume: re-attached {len(running)} running Trial(s), {pending} retry(ies) pending")
        return running

    def report_evaluator_change_since(self, trials: list[TrialRecord]) -> None:
        """Say so when the Study's last complete Trial was scored by an Evaluator other than this fit's."""
        complete = [trial for trial in trials if trial.state == "complete"]
        if not complete:
            return
        last = complete[-1]
        scored_id = self.ledger.reads.first_score(last.id).evaluator_id
        if scored_id != self.evaluator.id:
            self.report(
                f"resume: evaluator changed since trial {last.trial_number} "
                f"({scored_id} → {self.evaluator.id}); the minimiser has losses from both"
            )

    def due_retries(self) -> Iterator[TrialRecord]:
        """Failed Trials with no Retry yet and a Retry due, oldest failure first."""
        for trial in self.ledger.study_unretried_failures():
            earlier_classes = failure_classes(self.ledger.reads.retry_chain(trial.id)[:-1])
            if policy.retry_due(trial.failure_class, earlier_classes, self.spec.max_retries):
                yield trial

    def remove_unrecorded_trial_dirs(self, trials: list[TrialRecord]) -> None:
        """A trial dir past the last recorded Trial was rendered just before a crash; no job ran from it."""
        last_number = max((trial.trial_number for trial in trials), default=0)
        for trial_dir in unrecorded_after(self.spec, last_number):
            shutil.rmtree(trial_dir.path)
            self.report(f"resume: removed {trial_dir.name}, rendered but never recorded")

    def reattach(self, trial: TrialRecord) -> RunningTrial:
        """A Trial left rendered or submitted: adopt its job by name, or submit it if it never was."""
        trial_dir = TrialDir.of(self.spec, trial.trial_number)
        prepared = PreparedTrial(trial_dir, trial.job_name, trial.config_hash, trial.model_version)
        job_id = trial.job_id
        if trial.state == "rendered":
            job_id = self.backend.find_by_name(trial.job_name)
            if job_id is None:
                job_id = self.backend.submit(prepared.trial_dir.job_files(), prepared.job_name)
                self.report(f"resume: trial {trial.trial_number} was rendered but not submitted; submitted")
            else:
                self.report(f"resume: trial {trial.trial_number} was submitted but not recorded; adopted job {job_id}")
            self.ledger.record_submitted(trial.id, job_id)
        identity = TrialIdentity(trial.trial_number, trial.optuna_trial_number, trial.params, trial.retry_of)
        return RunningTrial(trial.id, identity, prepared, job_id, trial_frame.prepared_evaluator_id(trial_dir))


def failure_classes(failed_trials: list[TrialRecord]) -> list[str]:
    """The recorded classes of failed Trials, such as the earlier links of a retry chain."""
    return [trial.failure_class for trial in failed_trials if trial.failure_class is not None]
