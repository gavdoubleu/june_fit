"""TrialStore: queries on a temporary database."""

import pytest

from june_fit.trial_store import TrialIdentity, TrialStore, TrialStoreError


def add_failed_trial(store: TrialStore, trial_number: int, retry_of: int | None = None) -> int:
    return store.add_render_failed(
        TrialIdentity(trial_number, trial_number - 1, {"x": 0.5}, retry_of),
        study_name="toy",
        seed=7,
        spec_hash="spec",
        job_name=f"job-{trial_number}",
        failure_reason="render failed",
    )


def test_retry_chain_of_an_original_is_itself(tmp_path):
    with TrialStore(tmp_path) as store:
        store.add_study("toy", "spec")
        original = add_failed_trial(store, 1)
        assert [trial.id for trial in store.retry_chain(original)] == [original]


def test_retry_chain_runs_from_the_original_to_the_trial(tmp_path):
    with TrialStore(tmp_path) as store:
        store.add_study("toy", "spec")
        original = add_failed_trial(store, 1)
        add_failed_trial(store, 2)
        first_retry = add_failed_trial(store, 3, retry_of=original)
        second_retry = add_failed_trial(store, 4, retry_of=first_retry)
        assert [trial.id for trial in store.retry_chain(second_retry)] == [original, first_retry, second_retry]


def test_retry_chain_raises_on_a_dangling_retry_of(tmp_path):
    with TrialStore(tmp_path) as store:
        store.add_study("toy", "spec")
        original = add_failed_trial(store, 1)
        retry = add_failed_trial(store, 2, retry_of=original)
        store.connection.execute("PRAGMA foreign_keys=OFF")
        store.connection.execute("UPDATE trials SET retry_of = 999 WHERE id = ?", (retry,))
        with pytest.raises(TrialStoreError, match="no Trial with id 999"):
            store.retry_chain(retry)


def test_failure_class_stored_before_the_rename_reads_as_resource_limit(tmp_path):
    with TrialStore(tmp_path) as store:
        store.add_study("toy", "spec")
        trial_id = add_failed_trial(store, 1)
        store.connection.execute("UPDATE trials SET failure_class = 'timeout' WHERE id = ?", (trial_id,))
        assert store.trial(trial_id).failure_class == "resource_limit"
