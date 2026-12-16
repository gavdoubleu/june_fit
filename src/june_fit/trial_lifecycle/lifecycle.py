"""TrialLifecycle: start, poll and recover Trials; FitLoop decides only when.

start asks, prepares and submits one Trial: the oldest pending Retry, else the Study's first Trial (its
smoke run) at the initial values (decided by the database, not Optuna), else a new ask. Every read that
decides what runs next is of the current Study only. Pending Retries are never stored: they
are worked out from the database on every start. A Trial whose configs fail to render for its values is a Model failure with no job or
trial dir, recorded and told FAIL like any other; start returns its end. Every end says whether it is
the first Trial (the Study's smoke run or a Retry of it), so FitLoop does no first-Trial detection. poll_jobs polls
every running Trial's job in one backend call; poll_trial takes one Trial's status from it (or polls the
job itself) and, once the job has finished, collects and records the Trial. recover repairs whatever a crash, kill or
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
from june_fit.backends import ExecutionBackend, JobStatus, SlurmError, SubmitError
from june_fit.evaluator import Evaluator, recorded_evaluator_id
from june_fit.fit_spec import FitSpec
from june_fit.trial_dir import TrialDir, unrecorded_after
from june_fit.trial_frame import PreparedTrial
from june_fit.trial_lifecycle import policy
from june_fit.trial_lifecycle.ledger import TrialLedger
from june_fit.trial_store import FINAL_STATES, TrialIdentity, TrialRecord

Prepare = Callable[[FitSpec, int, dict[str, Any], int, Evaluator, str], PreparedTrial]


class SubmitFailedOnResume(Exception):
    """recover re-attached the Trials in running, but could not submit one it found rendered and never submitted.

    That Trial stays rendered, to be submitted on the next resume.
    """

    def __init__(self, running: list[RunningTrial], error: SubmitError):
        self.running = running
        self.error = error
        super().__init__(str(error))


@dataclass(frozen=True)
class TrialEnd:
    """How one Trial ended: complete, or failed with its recorded class and reason.

    is_first_trial is true for the Study's first Trial (its smoke run) and any Retry of it. log_files are the job's stderr and stdout,
    or empty if no job was submitted. evaluator_change is (expected id, recorded id) when the job ran
    an Evaluator other than both the fit's and the one the Trial was prepared under (ADR-0002).
    cleanup_exit is a complete Trial's failed (non-zero) cleanup exit code, else None (ADR-0003).
    """

    trial_id: int
    trial_number: int
    is_first_trial: bool
    log_files: tuple[Path, ...]
    failure_class: str | None = None
    failure_reason: str | None = None
    evaluator_change: tuple[str, str] | None = None
    cleanup_exit: int | None = None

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
        seed = retried.seed if retried is not None else self.spec.trial_seed(trial_number)
        optuna_trial_number, values = self.ledger.ask(fixed_values)
        identity = TrialIdentity(trial_number, optuna_trial_number, values, seed, retried.id if retried else None)
        try:
            prepared = self.prepare(self.spec, trial_number, values, seed, self.evaluator, self.job_name(trial_number))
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
            job_name=self.job_name(identity.trial_number),
            failure_reason=failure_reason,
        )
        trial_name = TrialDir.of(self.spec, identity.trial_number).name
        self.report(f"{trial_name}: {trial_frame.MODEL_FAILURE} failure: {failure_reason}")
        return self.trial_end(self.ledger.reads.retry_chain(trial_id), trial_frame.MODEL_FAILURE, failure_reason)

    def job_name(self, trial_number: int) -> str:
        return trial_frame.job_name(self.spec, self.ledger.reads.fit_token().token, trial_number)

    def poll_jobs(self, running: list[RunningTrial]) -> dict[str, JobStatus]:
        """The status of each running Trial's job, keyed by job id, from one poll_many call."""
        return self.backend.poll_many([trial.job_id for trial in running])

    def poll_trial(self, running: RunningTrial, status: JobStatus | None = None) -> TrialEnd | None:
        """Once running's job has finished, collect and record the Trial and return its end.

        status is the job's status from poll_jobs; without one, the job is polled now.
        """
        if status is None:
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
        end = self.trial_end(chain)
        if cleanup_exit := trial_frame.cleanup_exit(prepared.trial_dir):
            logs = " and ".join(str(log_file) for log_file in prepared.trial_dir.log_files)
            self.report(
                f"warning: {prepared.trial_dir.name}: cleanup exited {cleanup_exit}; the Trial is complete and its "
                f"model output is left in place. See {logs}"
            )
            end = dataclasses.replace(end, cleanup_exit=cleanup_exit)
        # A re-attached Trial that ran the Evaluator it was prepared under is no change this fit made.
        if scored_id in (self.evaluator.id, running.prepared_evaluator_id):
            return end
        expected_id = running.prepared_evaluator_id or self.evaluator.id
        self.report(
            f"{prepared.trial_dir.name}: evaluator changed during the fit "
            f"({expected_id} → {scored_id}); scored under {scored_id}"
        )
        return dataclasses.replace(end, evaluator_change=(expected_id, scored_id))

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

        Reports last how many Trials it re-attached and how many Retries are pending. If a rendered Trial
        cannot be submitted, the rest are still re-attached, then SubmitFailedOnResume carries them.
        """
        self.remove_unrecorded_trial_dirs(self.ledger.reads.trials())
        for repair in self.ledger.sync_study():
            self.report(repair)
        trials = self.ledger.study_trials()
        running, submit_error = [], None
        for trial in trials:
            if trial.state in FINAL_STATES:
                continue
            try:
                running.append(self.reattach(trial))
            except SubmitError as error:
                submit_error = submit_error or error
        self.report_evaluator_change_since(trials)
        pending = sum(1 for _ in self.due_retries())
        if running or pending:
            self.report(f"resume: re-attached {len(running)} running Trial(s), {pending} retry(ies) pending")
        if submit_error is not None:
            raise SubmitFailedOnResume(running, submit_error)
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
            try:
                job_id = self.backend.find_by_name(trial.job_name)
            except SlurmError as error:  # submitting without the answer could duplicate the job
                raise SubmitError(
                    f"could not tell whether trial {trial.trial_number}'s job {trial.job_name} was submitted "
                    f"before the last fitter stopped, so it was not submitted again: {error}"
                ) from error
            if job_id is None:
                job_id = self.backend.submit(prepared.trial_dir.job_files(), prepared.job_name)
                self.report(f"resume: trial {trial.trial_number} was rendered but not submitted; submitted")
            else:
                self.report(f"resume: trial {trial.trial_number} was submitted but not recorded; adopted job {job_id}")
            self.ledger.record_submitted(trial.id, job_id)
        identity = TrialIdentity(trial.trial_number, trial.optuna_trial_number, trial.params, trial.seed, trial.retry_of)
        return RunningTrial(trial.id, identity, prepared, job_id, trial_frame.prepared_evaluator_id(trial_dir))


def failure_classes(failed_trials: list[TrialRecord]) -> list[str]:
    """The recorded classes of failed Trials, such as the earlier links of a retry chain."""
    return [trial.failure_class for trial in failed_trials if trial.failure_class is not None]
