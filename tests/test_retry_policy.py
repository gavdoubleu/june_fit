"""Retry policy: the class a failed Trial is recorded as, and whether a Retry is due for it.

earlier: failure classes of the Trials this one retries, oldest first.
"""

import pytest

from june_fit.trial_frame import Outcome
from june_fit.trial_lifecycle.policy import recorded_class, retry_due


@pytest.mark.parametrize(
    "collected, earlier, expected",
    [
        ("model", [], "model"),
        ("infrastructure", [], "infrastructure"),
        ("infrastructure", ["infrastructure", "infrastructure"], "infrastructure"),
        ("timeout", [], "timeout"),
        ("timeout", ["infrastructure"], "timeout"),
        ("timeout", ["timeout"], "model"),
    ],
)
def test_recorded_class(collected, earlier, expected):
    outcome = Outcome(failure_class=collected, failure_reason="why")
    assert recorded_class(outcome, earlier).failure_class == expected


def test_second_timeout_reason_says_it_timed_out_again():
    outcome = Outcome(failure_class="timeout", failure_reason="timeout: walltime")
    recorded = recorded_class(outcome, ["timeout"])
    assert recorded.failure_reason == "timed out again after one retry (timeout: walltime)"


def test_unchanged_class_keeps_its_reason():
    outcome = Outcome(failure_class="timeout", failure_reason="timeout: walltime")
    assert recorded_class(outcome, []).failure_reason == "timeout: walltime"


@pytest.mark.parametrize(
    "recorded, earlier, expected",
    [
        ("model", [], False),
        ("infrastructure", [], True),
        ("infrastructure", ["infrastructure"], True),
        ("infrastructure", ["infrastructure", "infrastructure"], False),
        ("timeout", [], True),
        ("timeout", ["infrastructure"], True),
    ],
)
def test_retry_due(recorded, earlier, expected):
    """max_retries 2."""
    assert retry_due(recorded, earlier, max_retries=2) is expected


def test_no_infrastructure_retry_when_max_retries_is_zero():
    assert retry_due("infrastructure", [], max_retries=0) is False
