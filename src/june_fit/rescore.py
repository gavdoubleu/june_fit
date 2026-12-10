"""Rescore: score finished Trials with fit.yaml's current evaluate command, without rerunning the model.

Each complete Trial not yet scored by the current evaluator_id gets an evaluate-only job in its rescore dir
(TrialDir.rescore), run through the backend fit.yaml's rescore_execution names (execution if it has none, never a
merge of the two), up to its max_concurrent at once. A valid result is
stored as a score under that evaluator_id via ScoreLedger; no Trial is added and the Study is never opened.
A failed evaluation is reported and not retried, and leaves no score. Trials that ran under another spec hash
are still scored, with a warning: their outputs may come from other run_vars than the evaluate command now gets.

Rescore holds the fit's lockfile, as the Trial database is opened exclusively. A rescore dir left by an
earlier rescore (failed, interrupted or crashed) is never reused: any job the backend still knows by its name
is cancelled and waited out, then the dir is cleared and the Trial rescored from scratch. Evaluation is cheap,
and reusing a finished job would repeat its failure even after the user fixed the cause.

A job the backend cannot submit (SubmitError) stops submission: running jobs are drained and scored, and the
rest are left for the next rescore, which clears the refused job's rescore dir like any other leftover.
"""

from __future__ import annotations

import shlex
import shutil
import time
from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from june_fit import trial_frame, trial_queries
from june_fit.backends import ExecutionBackend, SubmitError, make_backend, sbatch_flags
from june_fit.evaluator import Evaluator, recorded_evaluator_id
from june_fit.fit_spec import FitSpec
from june_fit.trial_dir import JobDir, TrialDir
from june_fit.trial_lifecycle.ledger import ScoreLedger
from june_fit.trial_store import DATABASE_FILE, FitLock, TrialRecord, TrialStore, TrialStoreError

# Trial numbers named in one spec-hash warning before the rest are only counted.
WARNED_TRIALS_SHOWN = 10


@dataclass
class RescoreSummary:
    evaluator_id: str
    scored: int = 0
    failures: list[str] = field(default_factory=list)
    # (rescorer's id, current id) once the Evaluator changed mid-rescore (ADR-0002); no more rescores start.
    evaluator_change: tuple[str, str] | None = None
    # The error that stopped submission, if a job could not be submitted; the Trials not started stay unscored.
    submit_error: SubmitError | None = None


@dataclass(frozen=True)
class RescoreJob:
    trial: TrialRecord
    rescore_dir: JobDir
    job_id: str


class Rescorer:
    def __init__(
        self,
        spec: FitSpec,
        ledger: ScoreLedger,
        backend: ExecutionBackend,
        evaluator: Evaluator,
        report: Callable[[str], None],
    ):
        self.spec = spec
        self.ledger = ledger
        self.backend = backend
        self.evaluator = evaluator
        self.summary = RescoreSummary(evaluator.id)
        self.report = report
        self.execution = spec.rescore_with()

    @property
    def evaluator_id(self) -> str:
        return self.evaluator.id

    def unscored(self) -> list[TrialRecord]:
        """Complete Trials with no score from the current evaluator, by Trial number."""
        return trial_queries.unscored(self.ledger.reads.trials(), self.ledger.reads.scores(), self.evaluator_id)

    def run(self) -> RescoreSummary:
        waiting = deque(self.unscored())
        for warning in spec_hash_warnings(waiting, self.spec.spec_hash()):
            self.report(warning)
        running: list[RescoreJob] = []
        while waiting or running:
            while waiting and len(running) < self.execution.max_concurrent:
                current_id = Evaluator.of(self.spec).id
                if self.summary.evaluator_change is None and current_id != self.evaluator_id:
                    self.summary.evaluator_change = (self.evaluator_id, current_id)
                if self.summary.evaluator_change is not None:
                    waiting.clear()
                    break
                try:
                    running.append(self.start(waiting.popleft()))
                except SubmitError as error:
                    self.summary.submit_error = error
                    self.report(f"rescore: a job could not be submitted; draining {len(running)} running job(s)")
                    waiting.clear()
            if not running:
                break
            time.sleep(self.execution.poll_interval)
            statuses = self.backend.poll_many([job.job_id for job in running])
            for job in list(running):
                status = statuses[job.job_id]
                if status.state.finished:
                    running.remove(job)
                    self.finish(job, trial_frame.collect(job.rescore_dir, status))
        return self.summary

    def start(self, trial: TrialRecord) -> RescoreJob:
        rescore_dir = TrialDir.of(self.spec, trial.trial_number).rescore(self.evaluator_id)
        job_name = trial_frame.rescore_job_name(
            self.spec, self.ledger.reads.fit_token().token, trial.trial_number, self.evaluator_id
        )
        if rescore_dir.path.exists():
            leftover_job_id = self.backend.find_by_name(job_name)
            if leftover_job_id is not None:
                self.report(
                    f"trial {trial.trial_number}: discarding rescore job {leftover_job_id} "
                    "left by an earlier rescore; running again"
                )
                self.cancel_and_wait(leftover_job_id)
            shutil.rmtree(rescore_dir.path)
        rescore_dir = trial_frame.prepare_rescore(self.spec, trial, self.evaluator)
        return RescoreJob(trial, rescore_dir, self.backend.submit(rescore_dir.job_files(), job_name))

    def cancel_and_wait(self, job_id: str) -> None:
        """Cancel job_id and wait until it has finished, so it never writes into a rescore dir being cleared."""
        self.backend.cancel(job_id)
        while not self.backend.poll(job_id).state.finished:
            time.sleep(self.execution.poll_interval)

    def finish(self, job: RescoreJob, outcome: trial_frame.Outcome) -> None:
        if outcome.result is None:
            logs = " and ".join(str(log_file) for log_file in job.rescore_dir.log_files)
            failure = f"trial {job.trial.trial_number}: {outcome.failure_reason} (see {logs})"
            self.summary.failures.append(failure)
            self.report(f"rescore failed: {failure}")
            return
        result = outcome.result
        scored_id = recorded_evaluator_id(job.rescore_dir) or self.evaluator_id
        if scored_id != self.evaluator_id:
            # Discarded, not recorded: a score under scored_id may already exist for this Trial.
            change = f"({self.evaluator_id} → {scored_id})"
            failure = f"trial {job.trial.trial_number}: evaluator changed during the rescore {change}; not scored"
            self.summary.failures.append(failure)
            self.summary.evaluator_change = self.summary.evaluator_change or (self.evaluator_id, scored_id)
            self.report(f"rescore failed: {failure}")
            return
        self.ledger.record_score(job.trial.id, self.evaluator_id, result.loss, result.status, result.terms)
        self.summary.scored += 1


def spec_hash_warnings(trials: Iterable[TrialRecord], current_hash: str) -> list[str]:
    """One warning per earlier spec hash among trials; Trials with no stored hash are skipped."""
    by_old_hash: dict[str, list[int]] = defaultdict(list)
    for trial in trials:
        if trial.spec_hash is not None and trial.spec_hash != current_hash:
            by_old_hash[trial.spec_hash].append(trial.trial_number)
    warnings = []
    for old_hash, trial_numbers in by_old_hash.items():
        shown = ", ".join(str(number) for number in trial_numbers[:WARNED_TRIALS_SHOWN])
        hidden = len(trial_numbers) - WARNED_TRIALS_SHOWN
        named = f"Trial{'s' if len(trial_numbers) > 1 else ''} {shown}" + (f" (+{hidden} more)" if hidden > 0 else "")
        warnings.append(
            f"warning: {named} ran under spec hash {old_hash}, not {current_hash}: Fit parameters, templates, "
            "render_glob, run command, run_vars, seed or seed_policy changed since, so their outputs may not match the "
            "current evaluate inputs"
        )
    return warnings


def run_rescore(spec: FitSpec, report: Callable[[str], None] = print) -> RescoreSummary:
    if not (spec.paths.trial_root / DATABASE_FILE).exists():
        raise TrialStoreError(f"no Trial database in {spec.paths.trial_root}; nothing to rescore")
    evaluator = Evaluator.of(spec)
    with FitLock(spec.paths.trial_root, report), TrialStore(spec.paths.trial_root) as store:
        ledger = ScoreLedger(store)
        execution = spec.rescore_with()
        if execution.slurm is not None:
            report(f"rescore sbatch flags: {shlex.join(sbatch_flags(execution.slurm))}")
        backend = make_backend(execution, spec.paths.trial_root, ledger.reads.fit_token().created_at, report=report)
        return Rescorer(spec, ledger, backend, evaluator, report).run()
