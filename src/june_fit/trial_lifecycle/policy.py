"""Retry policy: two pure functions, so no failure class passes through the policy twice.

Finishing a Trial calls recorded_class once on the collected Outcome; deciding whether a Retry is due
calls retry_due on the class already recorded.
"""

from __future__ import annotations

import dataclasses

from june_fit.trial_frame import INFRASTRUCTURE_FAILURE, MODEL_FAILURE, RESOURCE_LIMIT_FAILURE, Outcome


def recorded_class(collected: Outcome, earlier_classes: list[str]) -> Outcome:
    """The failed Outcome to record: a Resource-limit failure with another earlier in its chain becomes Model."""
    if collected.failure_class == RESOURCE_LIMIT_FAILURE and RESOURCE_LIMIT_FAILURE in earlier_classes:
        return dataclasses.replace(
            collected,
            failure_class=MODEL_FAILURE,
            failure_reason=f"hit a resource limit again after one retry ({collected.failure_reason})",
        )
    return collected


def retry_due(recorded: str, earlier_classes: list[str], max_retries: int) -> bool:
    """Whether a Trial failed with this recorded class is retried with the same params.

    Resource-limit: always (recorded_class has already made a second one Model). Infrastructure: while fewer
    than max_retries Trials precede it in its chain. Model: never.
    """
    if recorded == RESOURCE_LIMIT_FAILURE:
        return True
    if recorded == INFRASTRUCTURE_FAILURE:
        return len(earlier_classes) < max_retries
    return False
