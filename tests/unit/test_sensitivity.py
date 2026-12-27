import math

import pytest

from fraud_platform.evaluation.cost import CostAssumptions
from fraud_platform.evaluation.sensitivity import one_at_a_time

BASELINE = CostAssumptions(
    missed_fraud_loss_share=1.0, review_cost=3, declined_good_cost=15, review_catch_share=0.8
)
GRID: dict[str, list[float]] = {
    "missed_fraud_loss_share": [0.5, 0.75, 1.0],
    "review_cost": [1, 3, 5, 10],
    "declined_good_cost": [5, 15, 30, 50],
    "review_catch_share": [0.6, 0.8, 0.95],
}


def test_grid_changes_one_assumption_at_a_time() -> None:
    values = [
        (
            scenario.name,
            scenario.assumptions.missed_fraud_loss_share,
            scenario.assumptions.review_cost,
            scenario.assumptions.declined_good_cost,
            scenario.assumptions.review_catch_share,
        )
        for scenario in one_at_a_time(BASELINE, GRID)
    ]
    assert values == [
        ("baseline", 1, 3, 15, 0.8),
        ("missed_fraud_loss_share=0.5", 0.5, 3, 15, 0.8),
        ("missed_fraud_loss_share=0.75", 0.75, 3, 15, 0.8),
        ("review_cost=1", 1, 1, 15, 0.8),
        ("review_cost=5", 1, 5, 15, 0.8),
        ("review_cost=10", 1, 10, 15, 0.8),
        ("declined_good_cost=5", 1, 3, 5, 0.8),
        ("declined_good_cost=30", 1, 3, 30, 0.8),
        ("declined_good_cost=50", 1, 3, 50, 0.8),
        ("review_catch_share=0.6", 1, 3, 15, 0.6),
        ("review_catch_share=0.95", 1, 3, 15, 0.95),
    ]


def test_names_do_not_depend_on_the_number_type_and_never_round() -> None:
    whole = one_at_a_time(BASELINE, {"review_cost": [5]})
    decimal = one_at_a_time(BASELINE, {"review_cost": [5.0]})
    assert whole == decimal
    assert [scenario.name for scenario in whole] == [scenario.name for scenario in decimal]
    close = one_at_a_time(BASELINE, {"review_cost": [5.00000001, 5.00000002]})
    assert [scenario.name for scenario in close[1:]] == [
        "review_cost=5.00000001",
        "review_cost=5.00000002",
    ]


@pytest.mark.parametrize(
    ("alternatives", "message"),
    [
        ({"fraud_cost": [1.0]}, "fraud_cost"),
        ({"review_cost": []}, "review_cost"),
        ({"review_cost": [5, 5.0]}, "review_cost"),
        ({"review_cost": [3, 3]}, "review_cost"),
        ({"review_cost": [-1.0]}, "review_cost"),
        ({"review_cost": [math.nan]}, "review_cost"),
        ({"declined_good_cost": [math.inf]}, "declined_good_cost"),
        ({"review_catch_share": [1.1]}, "review_catch_share"),
        ({"missed_fraud_loss_share": [math.nan]}, "missed_fraud_loss_share"),
    ],
)
def test_bad_alternatives_are_refused(alternatives: dict[str, list[float]], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        one_at_a_time(BASELINE, alternatives)
