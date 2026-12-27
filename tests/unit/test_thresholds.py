import math
from itertools import combinations_with_replacement

import numpy as np
import pytest

from fraud_platform.evaluation.cost import CostAssumptions, Decision, decision_cost
from fraud_platform.evaluation.thresholds import (
    DecisionThresholds,
    ThresholdChoice,
    choose_thresholds,
)

ASSUMPTIONS = CostAssumptions(
    missed_fraud_loss_share=1, review_cost=5, declined_good_cost=20, review_catch_share=0.8
)


def choose(
    labels: list[int],
    scores: list[float],
    amounts: list[float],
    assumptions: CostAssumptions = ASSUMPTIONS,
) -> ThresholdChoice:
    return choose_thresholds(
        validation_labels=np.array(labels),
        validation_scores=np.array(scores),
        validation_amounts=np.array(amounts),
        assumptions=assumptions,
    )


def test_threshold_values_belong_to_the_stricter_decision() -> None:
    decisions = DecisionThresholds(review=0.3, decline=0.7).decide(np.array([0.29, 0.3, 0.7]))
    assert decisions.tolist() == [Decision.APPROVE, Decision.REVIEW, Decision.DECLINE]


@pytest.mark.parametrize(("review", "decline"), [(0.7, 0.3), (math.nan, 0.5), (0.5, math.nan)])
def test_thresholds_out_of_order_are_rejected(review: float, decline: float) -> None:
    with pytest.raises(ValueError, match="review"):
        DecisionThresholds(review=review, decline=decline)


def test_hand_computed_choice() -> None:
    choice = choose([1, 0, 1, 0], [0.9, 0.6, 0.5, 0.1], [100, 30, 50, 30])
    # Decline the first fraud for 0. Review the next two for 5 each, and lose 20% of 50.
    assert choice.thresholds == DecisionThresholds(review=0.5, decline=0.9)
    assert choice.cost.total == pytest.approx(5 + 5 + 10)
    assert choice.approve_all_cost.total == pytest.approx(150)
    assert choice.saving == pytest.approx(130)


def test_equal_scores_get_the_same_decision() -> None:
    choice = choose([1, 0, 0], [0.8, 0.8, 0.2], [100, 30, 30])
    # Declining both costs 20, reviewing both costs 5 + 5 + 20.
    assert choice.thresholds == DecisionThresholds(review=0.8, decline=0.8)
    assert choice.cost.total == pytest.approx(20)


def test_equal_costs_choose_the_lighter_intervention() -> None:
    # Approving both loses 12.5, and reviewing both costs 5 + 5 + 2.5.
    without_decline = CostAssumptions(
        missed_fraud_loss_share=1, review_cost=5, declined_good_cost=1000, review_catch_share=0.8
    )
    choice = choose([1, 0], [0.5, 0.5], [12.5, 10], without_decline)
    assert choice.thresholds == DecisionThresholds(review=math.inf, decline=math.inf)
    assert choice.saving == 0


@pytest.mark.parametrize("free", [False, True])
def test_without_fraud_everything_is_approved(free: bool) -> None:
    nothing = CostAssumptions(
        missed_fraud_loss_share=0, review_cost=0, declined_good_cost=0, review_catch_share=0
    )
    choice = choose([0, 0, 0], [0.9, 0.5, 0.1], [10, 20, 30], nothing if free else ASSUMPTIONS)
    assert choice.thresholds == DecisionThresholds(review=math.inf, decline=math.inf)
    assert choice.cost == choice.approve_all_cost
    assert choice.cost.total == 0


def test_empty_or_invalid_data_is_rejected() -> None:
    with pytest.raises(ValueError, match="labels"):
        choose([], [], [])
    with pytest.raises(ValueError, match="scores"):
        choose([0, 1], [0.5, math.nan], [1, 1])


@pytest.mark.parametrize("seed", range(60))
def test_choice_matches_brute_force(seed: int) -> None:
    generator = np.random.default_rng(seed)
    rows = int(generator.integers(1, 25))
    labels = generator.integers(0, 2, rows)
    # One decimal makes repeated scores common.
    scores = generator.integers(0, 11, rows) / 10
    amounts = generator.integers(0, 60, rows).astype(np.float64)
    assumptions = CostAssumptions(
        missed_fraud_loss_share=float(generator.integers(0, 5)) / 4,
        review_cost=float(generator.integers(0, 10)),
        declined_good_cost=float(generator.integers(0, 40)),
        review_catch_share=float(generator.integers(0, 5)) / 4,
    )

    candidates = []
    for review, decline in combinations_with_replacement([*np.unique(scores), math.inf], 2):
        decisions = DecisionThresholds(review=review, decline=decline).decide(scores)
        candidates.append(
            (
                decision_cost(labels, amounts, decisions, assumptions).total,
                int((decisions != Decision.APPROVE).sum()),
                int((decisions == Decision.DECLINE).sum()),
            )
        )

    choice = choose_thresholds(
        validation_labels=labels,
        validation_scores=scores,
        validation_amounts=amounts,
        assumptions=assumptions,
    )
    chosen = choice.thresholds.decide(scores)
    assert (
        choice.cost.total,
        int((chosen != Decision.APPROVE).sum()),
        int((chosen == Decision.DECLINE).sum()),
    ) == min(candidates)
