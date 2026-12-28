import math

import numpy as np
import pytest

from fraud_platform.evaluation.thresholds import DecisionThresholds
from fraud_platform.registry.policy import Decision, DecisionPolicy

NAMES = {0: Decision.APPROVE, 1: Decision.REVIEW, 2: Decision.DECLINE}


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (0.0, "approve"),
        (math.nextafter(0.2, 0), "approve"),
        (0.2, "review"),
        (math.nextafter(0.7, 0), "review"),
        (0.7, "decline"),
        (1.0, "decline"),
    ],
)
def test_score_equal_to_a_threshold_gets_the_stricter_decision(score: float, expected: str) -> None:
    assert DecisionPolicy(review=0.2, decline=0.7).decide(score) == expected


@pytest.mark.parametrize(
    ("review", "decline", "expected"),
    [
        (math.inf, math.inf, "approve"),
        (0.5, math.inf, "review"),
        (0.5, 0.5, "decline"),
        (0.0, 1.0, "decline"),
    ],
)
def test_infinity_turns_a_decision_off(review: float, decline: float, expected: str) -> None:
    assert DecisionPolicy(review=review, decline=decline).decide(1.0) == expected


def test_decisions_are_the_ones_of_the_evaluation() -> None:
    random = np.random.default_rng(7)
    limits = [0.0, 0.0087, 0.1497, 1.0, math.inf]
    for review in limits:
        for decline in (limit for limit in limits if limit >= review):
            near = [
                near
                for limit in (review, decline)
                if limit <= 1
                for near in (math.nextafter(limit, 0), limit, math.nextafter(limit, 1))
            ]
            scores = np.array([*near, *random.random(50)])
            batch = DecisionThresholds(review=review, decline=decline).decide(scores)
            policy = DecisionPolicy(review=review, decline=decline)
            assert [policy.decide(score) for score in scores.tolist()] == [
                NAMES[int(decision)] for decision in batch
            ]


@pytest.mark.parametrize("limit", [math.nan, -0.1, 1.1, -math.inf, 1, "0.5", None, True])
def test_bad_threshold_is_refused(limit: object) -> None:
    with pytest.raises(ValueError, match="A threshold must be a float"):
        DecisionPolicy(review=limit, decline=math.inf)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="A threshold must be a float"):
        DecisionPolicy(review=0.0, decline=limit)  # type: ignore[arg-type]


def test_thresholds_out_of_order_are_refused() -> None:
    with pytest.raises(ValueError, match="must not be above"):
        DecisionPolicy(review=0.6, decline=0.5)


@pytest.mark.parametrize("score", [math.nan, -0.1, 1.1, math.inf, 1, "0.5", None, np.float32(0.5)])
def test_bad_score_never_gets_a_decision(score: object) -> None:
    with pytest.raises(ValueError, match="The score must be a float"):
        DecisionPolicy(review=0.2, decline=0.7).decide(score)  # type: ignore[arg-type]
