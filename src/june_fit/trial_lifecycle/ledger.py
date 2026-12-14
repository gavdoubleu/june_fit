"""TrialLedger: the only writer of the Trial database and the Study; others read through ledger.reads.
ScoreLedger, for rescore, writes scores only and never opens the Study.

Write order, so a crash between the two writes is always repairable by sync_study:
- ask: the Study first (an Optuna trial with no database row is an orphaned ask, told FAIL on restart).
- Trial end (complete, failed, render failed): the database first (a final Trial still RUNNING in Optuna
  is told again on restart, with the loss first recorded).
- rendered and submitted touch only the database.

Each record_* returns only after every store it writes is written. sync_study needs no backend and no
disk beyond the two stores.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from june_fit import minimiser, trial_queries
from june_fit.evaluator import Evaluator
from june_fit.fit_spec import FitSpec
from june_fit.trial_store import FINAL_STATES, TrialIdentity, TrialReads, TrialRecord, TrialStore, TrialStoreError


class TrialsStillRunning(TrialStoreError):
    """A new Study was asked for while the current one still has Trials rendered or submitted."""


class SeedSpecMismatch(TrialStoreError):
    """--seed-from named a spec that differs from the current one in more than parameter bounds."""


class TrialLedger:
    def __init__(self, store: TrialStore, study: minimiser.Minimiser, study_name: str, spec_hash: str):
        self._store = store
        self.reads: TrialReads = store
        self.study = study
        self.study_name = study_name
        self.spec_hash = spec_hash

    @classmethod
    def open(cls, spec: FitSpec, store: TrialStore) -> TrialLedger:
        """Open the current Study, or record the first, refusing a changed spec, before its journal is opened."""
        spec_hash = spec.spec_hash()
        study_name = store.resume_study(spec.name, spec_hash)
        return cls(store, minimiser.Minimiser(spec, study_name), study_name, spec_hash)

    @classmethod
    def open_new_study(
        cls, spec: FitSpec, store: TrialStore, report: Callable[[str], None], seed_from: FitSpec | None = None
    ) -> TrialLedger:
        """Start a new Study seeded with this spec's complete Trials scored by its Evaluator; it becomes current.

        seed_from, an earlier spec that differs from spec only in parameter bounds, also seeds its Trials;
        any Trial outside spec's bounds is not seeded. Refused if seed_from differs in more than bounds.
        With no Study yet, the first is opened as by open. Refused while any Trial is still running.
        The studies row is written last: a crash before it leaves the old Study current, and the
        half-made Optuna study is discarded on the next try.
        """
        if store.current_study() is None:
            return cls.open(spec, store)
        unfinished = [trial for trial in store.trials() if trial.state not in FINAL_STATES]
        if unfinished:
            raise TrialsStillRunning(
                f"{len(unfinished)} Trial(s) still running; resume with fit (no --new-study) "
                "to collect them before starting a new Study"
            )
        spec_hash = spec.spec_hash()
        seeding_hashes = {spec_hash}
        if seed_from is not None:
            if seed_from.spec_hash_without_bounds() != spec.spec_hash_without_bounds():
                raise SeedSpecMismatch(
                    f"--seed-from {seed_from.path} differs from {spec.path} in more than parameter bounds "
                    "(parameter names, scale or type, templates, render_glob, run, run_vars, seed or seed_policy), "
                    "so its Trials' losses do not carry over"
                )
            seeding_hashes.add(seed_from.spec_hash())
        evaluator_id = Evaluator.of(spec).id
        study_name = next_study_name(spec.name, store.study_names())
        losses = store.scored_by(evaluator_id)
        complete = [trial for trial in store.trials() if trial.state == "complete"]
        this_spec = [trial for trial in complete if trial.spec_hash in seeding_hashes]
        in_bounds = [trial for trial in this_spec if spec.contains(trial.params)]
        seeds = [(trial.params, losses[trial.id]) for trial in in_bounds if trial.id in losses]
        if minimiser.discard_study(spec, study_name):
            report(f"new Study: discarded '{study_name}', left half-made by an earlier crash")
        study = minimiser.Minimiser(spec, study_name)
        study.seed(seeds)
        store.add_study(study_name, spec_hash)
        other_spec = len(complete) - len(this_spec)
        outside = len(this_spec) - len(in_bounds)
        report(
            f"new Study '{study_name}': seeded {len(seeds)} Trial(s) scored by evaluator {evaluator_id}"
            + (f"; not seeded: {other_spec} with another spec hash" if other_spec else "")
            + (f"; not seeded: {outside} outside the current bounds" if outside else "")
        )
        if unscored := len(in_bounds) - len(seeds):
            report(
                f"new Study: {unscored} complete Trial(s) with this spec are unscored by evaluator {evaluator_id}; "
                "run rescore first to seed them"
            )
        return cls(store, study, study_name, spec_hash)

    # Reads of the current Study

    def study_trials(self) -> list[TrialRecord]:
        return self._store.trials(self.study_name)

    def study_complete_count(self) -> int:
        """Complete Trials run in this Study; seeds are not Trials of it."""
        return trial_queries.study_complete_count(self._store.trials(self.study_name), self.study_name)

    def study_unretried_failures(self) -> list[TrialRecord]:
        return self._store.unretried_failures(self.study_name)

    def study_first_trial_number(self) -> int | None:
        """The Trial number of this Study's smoke run; None until it has been asked."""
        return self._store.first_trial_number(self.study_name)

    # Writes

    def ask(self, fixed_values: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        """A new Optuna trial, sampled or with fixed_values. Written to the Study only."""
        return self.study.ask(fixed_values)

    def record_rendered(
        self, identity: TrialIdentity, *, job_name: str, config_hash: str | None, model_version: str | None
    ) -> int:
        return self._store.add_rendered(
            identity,
            study_name=self.study_name,
            spec_hash=self.spec_hash,
            job_name=job_name,
            config_hash=config_hash,
            model_version=model_version,
        )

    def record_submitted(self, trial_id: int, job_id: str) -> None:
        self._store.mark_submitted(trial_id, job_id)

    def record_render_failed(self, identity: TrialIdentity, *, job_name: str, failure_reason: str) -> int:
        """A Trial whose configs failed to render: database row, then told FAIL."""
        trial_id = self._store.add_render_failed(
            identity,
            study_name=self.study_name,
            spec_hash=self.spec_hash,
            job_name=job_name,
            failure_reason=failure_reason,
        )
        self.study.tell(identity.optuna_trial_number, None)
        return trial_id

    def record_failed(self, trial_id: int, identity: TrialIdentity, failure_class: str, failure_reason: str) -> None:
        self._store.mark_failed(trial_id, failure_class, failure_reason)
        self.study.tell(identity.optuna_trial_number, None)

    def record_complete(
        self, trial_id: int, identity: TrialIdentity, evaluator_id: str, loss: float, status: str, terms: Any
    ) -> None:
        self._store.mark_complete(trial_id, evaluator_id, loss, status, terms)
        self.study.tell(identity.optuna_trial_number, loss)

    def sync_study(self) -> list[str]:
        """Bring the Study into step with the database; return what was repaired, one line each.

        WAITING trials are failed; an ask with no database row is told FAIL; a final Trial still
        RUNNING in Optuna is told again, with the loss first recorded.
        """
        repairs = [
            f"resume: Optuna trial {optuna_trial_number} was enqueued but never asked; told FAIL"
            for optuna_trial_number in self.study.fail_waiting()
        ]
        trials = self.study_trials()
        unfinished = self.study.running_numbers()
        recorded = {trial.optuna_trial_number for trial in trials}
        for optuna_trial_number in sorted(unfinished - recorded):
            self.study.tell(optuna_trial_number, None)
            repairs.append(f"resume: Optuna trial {optuna_trial_number} was asked but never recorded; told FAIL")
        for trial in trials:
            if trial.state in FINAL_STATES and trial.optuna_trial_number in unfinished:
                loss = self._store.told_loss(trial.id) if trial.state == "complete" else None
                self.study.tell(trial.optuna_trial_number, loss)
                repairs.append(f"resume: trial {trial.trial_number} was {trial.state} but not told; told again")
        return repairs


class ScoreLedger:
    """Rescore's writer: adds scores to finished Trials. Never opens or tells the Study, adds no Trial."""

    def __init__(self, store: TrialStore):
        self._store = store
        self.reads: TrialReads = store

    def record_score(self, trial_id: int, evaluator_id: str, loss: float, status: str, terms: Any) -> None:
        self._store.add_score(trial_id, evaluator_id, loss, status, terms)


def next_study_name(fit_name: str, taken: set[str]) -> str:
    """<fit_name>-2, -3, ...: the first not yet recorded."""
    number = 2
    while f"{fit_name}-{number}" in taken:
        number += 1
    return f"{fit_name}-{number}"
