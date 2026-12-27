"""Review and decline thresholds with the lowest business cost, see ADR-004."""

from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from fraud_platform.evaluation.cost import (
    CostAssumptions,
    CostBreakdown,
    Decision,
    decision_cost,
    row_costs,
)
from fraud_platform.evaluation.metrics import Labels, Values, check_labels, check_values

# Totals only add costs that are not negative, so rounding stays far below this share of a total.
TIE_TOLERANCE = 1e-9


@dataclass(frozen=True, kw_only=True)
class DecisionThresholds:
    """A score equal to a threshold gets the stricter decision. Infinity turns a decision off."""

    review: float
    decline: float

    def __post_init__(self) -> None:
        # Before the comparison, which NumPy would round to the smaller type.
        object.__setattr__(self, "review", float(self.review))
        object.__setattr__(self, "decline", float(self.decline))
        if not self.review <= self.decline:
            raise ValueError("review must not be above decline, and neither can be nan")

    def decide(self, scores: Values) -> NDArray[np.integer[Any]]:
        # The check also converts to float64. In float32, close thresholds would become equal.
        score = check_values("scores", scores, scores.size, maximum=1)
        reviewed = np.where(score >= self.review, Decision.REVIEW, Decision.APPROVE)
        return np.where(score >= self.decline, Decision.DECLINE, reviewed)


@dataclass(frozen=True)
class ThresholdChoice:
    thresholds: DecisionThresholds
    cost: CostBreakdown
    approve_all_cost: CostBreakdown

    @property
    def saving(self) -> float:
        return self.approve_all_cost.total - self.cost.total


def _running_total(costs: NDArray[np.float64]) -> NDArray[np.float64]:
    return np.concatenate(([0.0], np.cumsum(costs)))


def _first_within(totals: NDArray[np.float64], limit: float) -> int:
    # Rounding can leave every total just above the limit.
    return int(np.flatnonzero(totals <= max(limit, totals.min()))[0])


def choose_thresholds(
    *,
    validation_labels: Labels,
    validation_scores: Values,
    validation_amounts: Values,
    assumptions: CostAssumptions,
) -> ThresholdChoice:
    """Exact minimum over every pair of distinct scores. Never call it with test data.

    Totals within a relative 1e-9 of the lowest one tie. A tie goes to the pair that
    approves more transactions, then to the one that declines fewer. Data without fraud therefore
    approves everything. Empty data is an error.
    """
    rows = check_labels(validation_labels).size
    scores = check_values("scores", validation_scores, rows, maximum=1)
    order = np.argsort(-scores, kind="stable")
    ranked = scores[order]
    # Equal scores cannot be separated, so they form one group that gets one decision.
    starts = np.concatenate(([0], np.flatnonzero(ranked[1:] != ranked[:-1]) + 1))

    def group_costs(decision: Decision) -> NDArray[np.float64]:
        costs = row_costs(validation_labels, validation_amounts, decision, assumptions)
        return np.add.reduceat(costs[order], starts)

    # Position i of each array is the cost of the first i groups, or of the groups after them.
    declined = _running_total(group_costs(Decision.DECLINE))
    approved = _running_total(group_costs(Decision.APPROVE)[::-1])[::-1]
    review = group_costs(Decision.REVIEW)
    # Each group is declined with all groups before it, or reviewed after the best cut so far.
    flagged = [0.0]
    for decline_all, review_group in zip(declined[1:].tolist(), review.tolist(), strict=True):
        flagged.append(min(decline_all, flagged[-1] + review_group))

    totals = np.array(flagged) + approved
    # Both cuts share one limit. With a limit each, two ties could add up to more than one.
    limit = float(totals.min()) * (1 + TIE_TOLERANCE)
    review_cut = _first_within(totals, limit)
    reviewed = _running_total(review[:review_cut][::-1])[::-1]
    decline_cut = _first_within(declined[: review_cut + 1] + reviewed + approved[review_cut], limit)

    # The threshold of a cut is the score of the last group before it.
    limits = np.concatenate(([np.inf], ranked[starts]))
    thresholds = DecisionThresholds(
        review=float(limits[review_cut]), decline=float(limits[decline_cut])
    )
    return ThresholdChoice(
        thresholds=thresholds,
        cost=decision_cost(
            validation_labels, validation_amounts, thresholds.decide(scores), assumptions
        ),
        approve_all_cost=decision_cost(
            validation_labels,
            validation_amounts,
            np.full(rows, Decision.APPROVE),
            assumptions,
        ),
    )
