import dataclasses
import math
from typing import Any

import numpy as np
import pytest

from fraud_platform.evaluation.cost import (
    CostAssumptions,
    CostBreakdown,
    Decision,
    decision_cost,
    row_costs,
)

ASSUMPTIONS = CostAssumptions(
    missed_fraud_loss_share=0.8, review_cost=5, declined_good_cost=10, review_catch_share=0.75
)
LABELS = np.array([1, 1, 1, 0, 0, 0])
AMOUNTS = np.array([100.0, 200.0, 300.0, 40.0, 50.0, 60.0])
APPROVE, REVIEW, DECLINE = Decision


def test_cost_of_every_decision_and_label() -> None:
    decisions = np.array([APPROVE, REVIEW, DECLINE, APPROVE, REVIEW, DECLINE])
    cost = decision_cost(LABELS, AMOUNTS, decisions, ASSUMPTIONS)
    # 100 x 0.8 approved, plus 200 x 0.8 x 0.25 that the review does not catch.
    assert cost.false_negatives == pytest.approx(80 + 40)
    assert cost.false_positives == pytest.approx(10)
    assert cost.reviews == pytest.approx(5 + 5)
    assert cost.total == pytest.approx(140)
    assert cost.per_thousand == pytest.approx(140 / 6 * 1000)


def test_approving_everything_without_fraud_costs_nothing() -> None:
    cost = decision_cost(np.zeros(6, dtype=np.int64), AMOUNTS, np.full(6, APPROVE), ASSUMPTIONS)
    assert cost == CostBreakdown(6, false_negatives=0, false_positives=0, reviews=0)
    assert cost.per_thousand == 0


@pytest.mark.parametrize("decision", list(Decision))
def test_row_costs_add_up_to_the_total(decision: Decision) -> None:
    total = decision_cost(LABELS, AMOUNTS, np.full(6, decision), ASSUMPTIONS).total
    assert row_costs(LABELS, AMOUNTS, decision, ASSUMPTIONS).sum() == pytest.approx(total)


def test_assumptions_have_no_defaults() -> None:
    fields = dataclasses.fields(CostAssumptions)
    assert all(field.default is dataclasses.MISSING for field in fields)
    assert all(field.default_factory is dataclasses.MISSING for field in fields)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("missed_fraud_loss_share", -0.1),
        ("missed_fraud_loss_share", 1.1),
        ("review_catch_share", 1.1),
        ("review_cost", -1),
        ("declined_good_cost", math.inf),
        ("review_cost", math.nan),
    ],
)
def test_assumptions_out_of_range_are_rejected(name: str, value: float) -> None:
    with pytest.raises(ValueError, match=name):
        dataclasses.replace(ASSUMPTIONS, **{name: value})


@pytest.mark.parametrize("value", ["5", None, True, [5.0]])
def test_an_assumption_that_is_not_a_number_is_rejected(value: object) -> None:
    change: dict[str, Any] = {"review_cost": value}
    with pytest.raises(ValueError, match="review_cost must be a number"):
        dataclasses.replace(ASSUMPTIONS, **change)


def test_a_small_number_type_does_not_overflow_the_total() -> None:
    small: Any = np.float16(3)
    assumptions = dataclasses.replace(ASSUMPTIONS, review_cost=small)
    rows = 30_000
    cost = decision_cost(
        np.zeros(rows, dtype=np.int64), np.full(rows, 10.0), np.full(rows, REVIEW), assumptions
    )
    # Without float, NumPy would compare in float16, where both sides are infinite.
    assert float(cost.total) == 90_000


def test_invalid_input_is_rejected() -> None:
    approved = np.full(6, APPROVE)
    with pytest.raises(ValueError, match="amounts"):
        decision_cost(LABELS, -AMOUNTS, approved, ASSUMPTIONS)
    with pytest.raises(ValueError, match="decisions"):
        decision_cost(LABELS, AMOUNTS, np.full(6, 3), ASSUMPTIONS)
    with pytest.raises(ValueError, match="decisions"):
        decision_cost(LABELS, AMOUNTS, approved[:5], ASSUMPTIONS)
    with pytest.raises(ValueError, match="labels"):
        decision_cost(LABELS[:0], AMOUNTS[:0], approved[:0], ASSUMPTIONS)
