"""Questions about Trials and their scores, answered once over plain record lists.

The status snapshot holds only records, and `status` reads it while a fitter holds the Trial
database, so these rules work on lists rather than SQL: the snapshot, the database (via
TrialStore.trials/scores), the fitter and rescore all ask the same functions. Kept free of Optuna,
as `status` must start fast.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import NamedTuple

from june_fit.trial_store import ScoreRecord, TrialRecord


class RankedTrial(NamedTuple):
    trial: TrialRecord
    loss: float


def ranked(trials: Iterable[TrialRecord], scores: Iterable[ScoreRecord], evaluator_id: str) -> list[RankedTrial]:
    """Complete Trials scored by evaluator_id, lowest loss first (ties by Trial number)."""
    losses = {score.trial_id: score.loss for score in scores if score.evaluator_id == evaluator_id}
    entries = [
        RankedTrial(trial, losses[trial.id]) for trial in trials if trial.state == "complete" and trial.id in losses
    ]
    return sorted(entries, key=lambda entry: (entry.loss, entry.trial.trial_number))


def unscored(trials: Iterable[TrialRecord], scores: Iterable[ScoreRecord], evaluator_id: str) -> list[TrialRecord]:
    """Complete Trials with no score from evaluator_id, in the order given."""
    scored_ids = {score.trial_id for score in scores if score.evaluator_id == evaluator_id}
    return [trial for trial in trials if trial.state == "complete" and trial.id not in scored_ids]


def other_evaluators(scores: Iterable[ScoreRecord], evaluator_id: str) -> dict[str, int]:
    """Score count per evaluator_id other than this one, in first-seen order."""
    return dict(Counter(score.evaluator_id for score in scores if score.evaluator_id != evaluator_id))


def study_complete_count(trials: Iterable[TrialRecord], study_name: str | None) -> int:
    """Complete Trials of study_name: those counted towards n_trials; Seeded Trials are not Trials of it.

    With no Study name (a snapshot by a fitter older than --new-study) the database holds one
    Study, so every complete Trial counts.
    """
    return sum(
        1 for trial in trials if trial.state == "complete" and (study_name is None or trial.study_name == study_name)
    )
