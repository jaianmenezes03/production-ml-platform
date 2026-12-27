import json
import math
from dataclasses import asdict, replace

import numpy as np
import pytest

from fraud_platform.evaluation.cost import CostAssumptions
from fraud_platform.evaluation.sensitivity import (
    Policy,
    Scenario,
    ScenarioResult,
    choose_policies,
    evaluate_policies,
    one_at_a_time,
)
from fraud_platform.evaluation.thresholds import DecisionThresholds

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


def choose(scenarios: list[Scenario], labels: list[int], scores: list[float]) -> list[Policy]:
    return choose_policies(
        scenarios,
        validation_labels=np.array(labels),
        validation_scores=np.array(scores),
        validation_amounts=np.array([100.0, 30.0, 50.0, 30.0]),
    )


def evaluate(
    policies: list[Policy], labels: list[int], scores: list[float], amounts: list[float]
) -> list[ScenarioResult]:
    return evaluate_policies(
        policies, labels=np.array(labels), scores=np.array(scores), amounts=np.array(amounts)
    )


def test_hand_computed_grid() -> None:
    labels, scores = [1, 0, 1, 0], [0.9, 0.6, 0.5, 0.1]
    policies = choose(one_at_a_time(BASELINE, GRID), labels, scores)
    results = evaluate(policies, labels, scores, [100, 30, 50, 30])
    # The first fraud is always declined for free and the last good transaction approved. In the
    # middle, declining costs one good customer, and reviewing costs two reviews plus the part of
    # the 50 that the review misses.
    decline, review = (0.5, 0.5), (0.5, 0.9)
    expected = {
        "baseline": (*decline, 15, 0, 1, 0, 150),
        "missed_fraud_loss_share=0.5": (*review, 11, 5, 0, 2, 75),
        "missed_fraud_loss_share=0.75": (*review, 13.5, 7.5, 0, 2, 112.5),
        "review_cost=1": (*review, 12, 10, 0, 2, 150),
        "review_cost=5": (*decline, 15, 0, 1, 0, 150),
        "review_cost=10": (*decline, 15, 0, 1, 0, 150),
        "declined_good_cost=5": (*decline, 5, 0, 1, 0, 150),
        "declined_good_cost=30": (*review, 16, 10, 0, 2, 150),
        "declined_good_cost=50": (*review, 16, 10, 0, 2, 150),
        "review_catch_share=0.6": (*decline, 15, 0, 1, 0, 150),
        "review_catch_share=0.95": (*review, 8.5, 2.5, 0, 2, 150),
    }
    assert [result.scenario for result in results] == list(expected)
    for result in results:
        assert result.transactions == 4
        assert (
            result.review_threshold,
            result.decline_threshold,
            result.total_cost,
            result.fraud_loss,
            result.false_declines,
            result.reviews,
            result.approve_all_cost,
        ) == pytest.approx(expected[result.scenario])


def test_thresholds_stay_frozen_on_other_data() -> None:
    scenarios = one_at_a_time(BASELINE, {"declined_good_cost": [30]})
    policies = choose(scenarios, [1, 0, 1, 0], [0.9, 0.6, 0.5, 0.1])
    # Every fraud scores below both good transactions, so a new choice would approve all for 60.
    results = evaluate(policies, [0, 0, 1, 1, 1], [0.9, 0.5, 0.4, 0.2, 0.0], [10, 10, 40, 15, 5])
    assert results == [
        ScenarioResult(
            scenario="baseline",
            missed_fraud_loss_share=1.0,
            review_cost=3,
            declined_good_cost=15,
            review_catch_share=0.8,
            review_threshold=0.5,
            decline_threshold=0.5,
            transactions=5,
            total_cost=90,
            fraud_loss=60,
            false_declines=2,
            reviews=0,
            approve_all_cost=60,
        ),
        ScenarioResult(
            scenario="declined_good_cost=30",
            missed_fraud_loss_share=1.0,
            review_cost=3,
            declined_good_cost=30,
            review_catch_share=0.8,
            review_threshold=0.5,
            decline_threshold=0.9,
            transactions=5,
            total_cost=93,
            fraud_loss=60,
            false_declines=1,
            reviews=1,
            approve_all_cost=60,
        ),
    ]


def test_a_decision_that_is_off_becomes_none_in_json() -> None:
    policies = [
        Policy(Scenario("off", BASELINE), DecisionThresholds(review=math.inf, decline=math.inf)),
        Policy(Scenario("no decline", BASELINE), DecisionThresholds(review=0.5, decline=math.inf)),
    ]
    results = evaluate(policies, [1, 0], [0.9, 0.1], [100, 30])
    off, no_decline = (json.loads(json.dumps(r.to_dict(), allow_nan=False)) for r in results)
    assert (off["review_threshold"], off["decline_threshold"]) == (None, None)
    assert (off["total_cost"], off["approve_all_cost"]) == (100, 100)
    assert (no_decline["review_threshold"], no_decline["decline_threshold"]) == (0.5, None)
    assert set(off) == {
        "scenario",
        "missed_fraud_loss_share",
        "review_cost",
        "declined_good_cost",
        "review_catch_share",
        "review_threshold",
        "decline_threshold",
        "transactions",
        "total_cost",
        "fraud_loss",
        "false_declines",
        "reviews",
        "approve_all_cost",
    }
    # Nothing else changes, and every value is a single number or text, never a list of rows.
    kept = {**asdict(results[1]), "decline_threshold": None}
    assert no_decline == kept
    # One review for 3, which misses 20% of the 100.
    totals = ("total_cost", "fraud_loss", "false_declines", "reviews", "approve_all_cost")
    assert [no_decline[name] for name in totals] == pytest.approx([23, 20, 0, 1, 100])
    assert all(isinstance(value, str | int | float | None) for value in no_decline.values())


def test_numpy_numbers_become_plain_json() -> None:
    three, half, one = np.array([3, 0.5, 1], dtype=np.float32)
    assumptions = replace(BASELINE, review_cost=three)
    thresholds = DecisionThresholds(review=half, decline=one)
    policy = Policy(Scenario("numpy", assumptions), thresholds)
    (result,) = evaluate([policy], [1, 0], [0.9, 0.1], [100, 30])
    saved = json.loads(json.dumps(result.to_dict(), allow_nan=False))
    assert (saved["review_cost"], saved["review_threshold"], saved["decline_threshold"]) == (
        3,
        0.5,
        1,
    )


def test_a_threshold_of_minus_infinity_is_refused() -> None:
    # It would become the same None as a decision that is off, and mean the opposite.
    for decline in (0.5, -math.inf):
        thresholds = DecisionThresholds(review=-math.inf, decline=decline)
        with pytest.raises(ValueError, match="minus infinity"):
            Policy(Scenario("all", BASELINE), thresholds)


def test_empty_or_repeated_scenarios_are_refused() -> None:
    labels, scores = [1, 0, 1, 0], [0.9, 0.6, 0.5, 0.1]
    scenario = Scenario("baseline", BASELINE)
    policy = Policy(scenario, DecisionThresholds(review=0.5, decline=0.5))
    for scenarios in ([], [scenario, scenario]):
        with pytest.raises(ValueError, match="scenario"):
            choose(scenarios, labels, scores)
    for policies in ([], [policy, policy]):
        with pytest.raises(ValueError, match="scenario"):
            evaluate(policies, labels, scores, [1, 1, 1, 1])
