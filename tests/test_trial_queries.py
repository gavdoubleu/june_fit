"""trial_queries: the one copy of each rule about Trials and scores, over hand-built records."""

from june_fit.trial_queries import other_evaluators, ranked, study_complete_count, unscored
from june_fit.trial_store import ScoreRecord, TrialRecord


def trial(trial_number: int, state: str = "complete", study_name: str = "toy") -> TrialRecord:
    return TrialRecord(
        id=trial_number * 10,
        trial_number=trial_number,
        optuna_trial_number=trial_number - 1,
        study_name=study_name,
        params={"x": float(trial_number)},
        seed=7,
        state=state,
        job_id=None,
        job_name=f"job-{trial_number}",
        retry_of=None,
        failure_class=None,
        failure_reason=None,
        config_hash=None,
        spec_hash="spec",
        model_version=None,
        rendered_at="2026-12-09T00:00:00+00:00",
        submitted_at=None,
        ended_at=None,
    )


def score(scored: TrialRecord, loss: float, evaluator_id: str = "current") -> ScoreRecord:
    return ScoreRecord(scored.id, evaluator_id, loss, "ok", "2026-12-09T00:00:00+00:00")


def test_ranked_orders_by_loss_then_trial_number():
    first, second, third = trial(1), trial(2), trial(3)
    scores = [score(third, 1.0), score(first, 2.0), score(second, 1.0)]
    assert [(entry.trial.trial_number, entry.loss) for entry in ranked([first, second, third], scores, "current")] == [
        (2, 1.0),
        (3, 1.0),
        (1, 2.0),
    ]


def test_ranked_leaves_out_trials_not_complete_even_when_scored():
    complete, failed = trial(1), trial(2, state="failed")
    scores = [score(complete, 2.0), score(failed, 1.0)]
    assert [entry.trial.trial_number for entry in ranked([complete, failed], scores, "current")] == [1]


def test_ranked_uses_only_the_given_evaluator():
    first, second = trial(1), trial(2)
    scores = [score(first, 5.0), score(second, 1.0, evaluator_id="old")]
    assert [entry.trial.trial_number for entry in ranked([first, second], scores, "current")] == [1]


def test_unscored_holds_complete_trials_scored_only_by_another_evaluator():
    scored, other_only, never, running = trial(1), trial(2), trial(3), trial(4, state="submitted")
    scores = [score(scored, 1.0), score(other_only, 1.0, evaluator_id="old")]
    assert unscored([scored, other_only, never, running], scores, "current") == [other_only, never]


def test_other_evaluators_counts_scores_per_other_evaluator():
    first, second = trial(1), trial(2)
    scores = [score(first, 1.0), score(first, 1.0, "old"), score(second, 1.0, "old"), score(second, 1.0, "older")]
    assert other_evaluators(scores, "current") == {"old": 2, "older": 1}


def test_study_complete_count_counts_only_the_studys_complete_trials():
    trials = [
        trial(1, study_name="toy"), trial(2, study_name="toy-2"), trial(3, "failed", "toy-2"), trial(4, study_name="toy-2"),
    ]
    assert study_complete_count(trials, "toy-2") == 2


def test_study_complete_count_with_no_study_name_counts_every_complete_trial():
    trials = [trial(1, study_name="toy"), trial(2, study_name="toy-2"), trial(3, "cancelled")]
    assert study_complete_count(trials, None) == 2
