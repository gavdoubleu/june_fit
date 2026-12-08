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

from typing import Any

from june_fit import minimiser
from june_fit.fit_spec import FitSpec
from june_fit.trial_store import FINAL_STATES, TrialIdentity, TrialReads, TrialStore


class TrialLedger:
    def __init__(self, store: TrialStore, study: minimiser.Minimiser, study_name: str, spec_hash: str, seed: int):
        self._store = store
        self.reads: TrialReads = store
        self.study = study
        self.study_name = study_name
        self.spec_hash = spec_hash
        self.seed = seed

    @classmethod
    def open(cls, spec: FitSpec, store: TrialStore) -> TrialLedger:
        """Record the Study (refusing a changed spec) before its journal is opened."""
        spec_hash = spec.spec_hash()
        store.ensure_study(spec.name, spec_hash)
        return cls(store, minimiser.Minimiser(spec, spec.name), spec.name, spec_hash, spec.seed)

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
            seed=self.seed,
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
            seed=self.seed,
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
        trials = self._store.trials()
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
