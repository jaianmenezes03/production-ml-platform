"""Business cost of approving, reviewing or declining transactions, see ADR-004."""

import math
from dataclasses import dataclass, fields
from enum import IntEnum
from numbers import Real
from typing import Any

import numpy as np
from numpy.typing import NDArray

from fraud_platform.evaluation.metrics import Labels, Values, check_labels, check_values


class Decision(IntEnum):
    APPROVE = 0
    REVIEW = 1
    DECLINE = 2


@dataclass(frozen=True, kw_only=True)
class CostAssumptions:
    """Business values chosen by the project owner, so none of them has a default.

    Costs use the currency of the transaction amounts and shares go from 0 to 1.
    """

    missed_fraud_loss_share: float
    review_cost: float
    declined_good_cost: float
    review_catch_share: float

    def __post_init__(self) -> None:
        for field in fields(self):
            value: object = getattr(self, field.name)
            if not isinstance(value, Real) or isinstance(value, bool):
                raise ValueError(f"{field.name} must be a number")
            # A small NumPy type would overflow in the totals.
            object.__setattr__(self, field.name, float(value))
        for name in ("missed_fraud_loss_share", "review_catch_share"):
            if not 0 <= getattr(self, name) <= 1:
                raise ValueError(f"{name} must be between 0 and 1")
        for name in ("review_cost", "declined_good_cost"):
            if not 0 <= getattr(self, name) < math.inf:
                raise ValueError(f"{name} must be finite and not negative")


@dataclass(frozen=True)
class CostBreakdown:
    """False negatives include the expected loss on reviewed frauds that the review misses."""

    transactions: int
    false_negatives: float
    false_positives: float
    reviews: float

    @property
    def total(self) -> float:
        return self.false_negatives + self.false_positives + self.reviews

    @property
    def per_thousand(self) -> float:
        return self.total / self.transactions * 1000


def _missed_share(decision: Decision, assumptions: CostAssumptions) -> float:
    return {
        Decision.APPROVE: 1.0,
        Decision.REVIEW: 1 - assumptions.review_catch_share,
        Decision.DECLINE: 0.0,
    }[decision]


def row_costs(
    labels: Labels, amounts: Values, decision: Decision, assumptions: CostAssumptions
) -> NDArray[np.float64]:
    """Expected cost of each transaction if all of them got the same decision."""
    fraud = check_labels(labels)
    amount = check_values("amounts", amounts, fraud.size)
    missed = _missed_share(decision, assumptions) * assumptions.missed_fraud_loss_share
    costs: NDArray[np.float64] = fraud * amount * missed
    if decision is Decision.REVIEW:
        costs += assumptions.review_cost
    if decision is Decision.DECLINE:
        costs += ~fraud * assumptions.declined_good_cost
    return costs


def decision_cost(
    labels: Labels,
    amounts: Values,
    decisions: NDArray[np.integer[Any]],
    assumptions: CostAssumptions,
) -> CostBreakdown:
    fraud = check_labels(labels)
    amount = check_values("amounts", amounts, fraud.size)
    if decisions.shape != fraud.shape or not np.isin(decisions, list(Decision)).all():
        raise ValueError("decisions must have one valid Decision per label")
    lost_amount = sum(
        _missed_share(decision, assumptions) * float(amount[fraud & (decisions == decision)].sum())
        for decision in Decision
    )
    declined_good = int((~fraud & (decisions == Decision.DECLINE)).sum())
    reviewed = int((decisions == Decision.REVIEW).sum())
    return CostBreakdown(
        transactions=fraud.size,
        false_negatives=assumptions.missed_fraud_loss_share * lost_amount,
        false_positives=assumptions.declined_good_cost * declined_good,
        reviews=assumptions.review_cost * reviewed,
    )
