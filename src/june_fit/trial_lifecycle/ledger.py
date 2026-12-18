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
from june_fit.trial_lifecycle import seeding
from june_fit.trial_store import FINAL_STATES, TrialIdentity, TrialReads, TrialRecord, TrialStore, TrialStoreError


class TrialsStillRunning(TrialStoreError):
    """A new Study was asked for while the current one still has Trials rendered or submitted."""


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
        cls,
        spec: FitSpec,
        store: TrialStore,
        report: Callable[[str], None],
        seed_from: FitSpec | None = None,
        seed_at: dict[str, float] | None = None,
    ) -> TrialLedger:
        """Start a new Study seeded with this spec's complete Trials scored by its Evaluator; it becomes current.

        seed_from, an earlier spec with this or another Trial database, also seeds its Trials. It may differ from
        spec in parameter bounds and, with seed_at giving their value in its Trials, in Fit parameters it lacks;
        the seeding module refuses any other difference. A Trial outside spec's bounds is not seeded.
        With no Study yet, the first is opened as by open, unless another Fit's Trials are to seed it.
        Refused while any Trial of this database is still running, or if seeding from another Fit finds no seed.
        Every refusal comes before the first write. The studies row is written last: a crash before it leaves
        the old Study current, and the half-made Optuna study is discarded on the next try.
        """
        added = {} if seed_from is None else seeding.check_request(spec, seed_from, seed_at or {})
        other_fit = seed_from is not None and seed_from.paths.trial_root != spec.paths.trial_root
        is_first = store.current_study() is None
        if is_first and not other_fit:
            return cls.open(spec, store)
        unfinished = [trial for trial in store.trials() if trial.state not in FINAL_STATES]
        if unfinished:
            raise TrialsStillRunning(
                f"{len(unfinished)} Trial(s) still running; resume with fit (no --new-study) "
                "to collect them before starting a new Study"
            )
        spec_hash = spec.spec_hash()
        evaluator_id = Evaluator.of(spec).id
        added_by_hash = {spec_hash: {}}
        if seed_from is not None and not other_fit:
            added_by_hash[seed_from.spec_hash()] = added
        own = seeding.harvest(spec, store.trials(), store.scores(), evaluator_id, added_by_hash)
        seeds = own.seeds
        earlier = None
        if other_fit:
            earlier = seeding.harvest_other_fit(spec, seed_from, evaluator_id, added)
            if not earlier.seeds:
                raise seeding.NothingToSeed(nothing_to_seed(seed_from, earlier, evaluator_id))
            seeds = earlier.seeds + own.seeds
        if added:
            from_earlier = earlier.seeds if other_fit else [s for s in own.seeds if s.trial.spec_hash != spec_hash]
            seeding.check_same_runs(spec, seed_from, from_earlier)

        study_name = spec.name if is_first else next_study_name(spec.name, store.study_names())
        if minimiser.discard_study(spec, study_name):
            report(f"new Study: discarded '{study_name}', left half-made by an earlier crash")
        study = minimiser.Minimiser(spec, study_name)
        study.seed([(seed.params, seed.loss) for seed in seeds])
        store.add_study(study_name, spec_hash)

        if earlier is not None:
            report(
                f"new Study '{study_name}': seeded {len(earlier.seeds)} Trial(s) of Fit '{seed_from.name}' "
                f"({seed_from.path}) scored by evaluator {evaluator_id}{earlier.left_out()}"
                + (f"; {earlier.running} still running there" if earlier.running else "")
            )
            if earlier.unscored:
                report(f"new Study: {rescore_hint(earlier.unscored, evaluator_id, seed_from)}")
        if not is_first:
            report(
                f"new Study '{study_name}': seeded {len(own.seeds)} Trial(s) scored by evaluator {evaluator_id}"
                + own.left_out()
            )
            if own.unscored:
                report(
                    f"new Study: {own.unscored} complete Trial(s) with this spec are unscored by evaluator "
                    f"{evaluator_id}; run rescore first to seed them"
                )
        startup = minimiser.startup_trials(spec)
        if added and startup is not None and startup <= len(seeds):
            report(
                f"warning: the {len(seeds)} seed(s) use up {spec.minimiser.sampler}'s n_startup_trials ({startup}), so it "
                f"models from the start, knowing little about {', '.join(added)}. For some random Trials first, stop "
                f"with Ctrl-C, set minimiser.sampler_kwargs.n_startup_trials to {len(seeds)} plus their number, and "
                "run fit again without --new-study"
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


def rescore_hint(unscored: int, evaluator_id: str, seed_from: FitSpec) -> str:
    return (
        f"{unscored} complete Trial(s) of {seed_from.path} are unscored by evaluator {evaluator_id}; "
        "give it the same evaluate command and run rescore on it first to seed them"
    )


def nothing_to_seed(seed_from: FitSpec, earlier: seeding.Harvest, evaluator_id: str) -> str:
    message = f"--seed-from {seed_from.path}: none of its Trials can be seeded{earlier.left_out()}"
    if earlier.unscored:
        message += f"; {rescore_hint(earlier.unscored, evaluator_id, seed_from)}"
    if earlier.running:
        message += f"; {earlier.running} still running"
    return message + ". To start without seeds, leave out --seed-from"
