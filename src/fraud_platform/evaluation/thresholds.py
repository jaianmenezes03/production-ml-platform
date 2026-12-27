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

# Cumulative sums carry rounding errors, so costs closer than this share of the scale are equal.
TIE_TOLERANCE = 1e-9


@dataclass(frozen=True, kw_only=True)
class DecisionThresholds:
    """A score equal to a threshold gets the stricter decision. Infinity turns a decision off."""

    review: float
    decline: float

    def __post_init__(self) -> None:
        if not self.review <= self.decline:
            raise ValueError("review must not be above decline, and neither can be nan")

    def decide(self, scores: Values) -> NDArray[np.integer[Any]]:
        reviewed = np.where(scores >= self.review, Decision.REVIEW, Decision.APPROVE)
        return np.where(scores >= self.decline, Decision.DECLINE, reviewed)


@dataclass(frozen=True)
class ThresholdChoice:
    thresholds: DecisionThresholds
    cost: CostBreakdown
    approve_all_cost: CostBreakdown

    @property
    def saving(self) -> float:
        return self.approve_all_cost.total - self.cost.total


def choose_thresholds(
    *,
    validation_labels: Labels,
    validation_scores: Values,
    validation_amounts: Values,
    assumptions: CostAssumptions,
) -> ThresholdChoice:
    """Exact minimum over every pair of distinct scores. Never call it with test data.

    Costs that tie go to the pair that approves more transactions, then to the one that declines
    fewer. Data without fraud therefore approves everything. Empty data is an error.
    """
    rows = check_labels(validation_labels).size
    scores = check_values("scores", validation_scores, rows, maximum=1)
    order = np.argsort(-scores, kind="stable")
    ranked = scores[order]
    # Equal scores cannot be separated, so a cut is only possible where the score changes.
    cuts = np.concatenate(([0], np.flatnonzero(ranked[1:] != ranked[:-1]) + 1, [rows]))

    def cost_above_cuts(decision: Decision) -> NDArray[np.float64]:
        costs = row_costs(validation_labels, validation_amounts, decision, assumptions)
        cumulative: NDArray[np.float64] = np.concatenate(([0.0], np.cumsum(costs[order])))[cuts]
        return cumulative

    approve, review, decline = (cost_above_cuts(decision) for decision in Decision)
    # With d rows declined and r rows declined or reviewed, the total cost is
    # (decline[d] - review[d]) + (review[r] - approve[r]) + approve[-1], where d <= r.
    # For each r, the best d is a running minimum, so one pass covers every pair.
    decline_part = decline - review
    review_part = review - approve
    totals = np.minimum.accumulate(decline_part) + review_part
    tolerance = TIE_TOLERANCE * (approve[-1] + review[-1] + decline[-1])
    review_cut = int(np.flatnonzero(totals <= totals.min() + tolerance)[0])
    allowed = decline_part[: review_cut + 1]
    decline_cut = int(np.flatnonzero(allowed <= allowed.min() + tolerance)[0])

    # A cut after n rows is the score of the row n, and no score reaches the cut before all rows.
    limits = np.concatenate(([np.inf], ranked[cuts[1:] - 1]))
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
