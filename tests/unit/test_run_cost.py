"""Cost of the decisions of a run, with labels that arrive later."""

from dataclasses import replace

import numpy as np
import pytest

from fraud_platform.evaluation.cost import CostAssumptions, Decision
from fraud_platform.evaluation.run_cost import RunPredictions, cost_of_run
from fraud_platform.evaluation.sensitivity import (
    Policy,
    Scenario,
    evaluate_policies,
    one_at_a_time,
)
from fraud_platform.evaluation.thresholds import DecisionThresholds

BASELINE = CostAssumptions(
    missed_fraud_loss_share=1.0, review_cost=3.0, declined_good_cost=15.0, review_catch_share=0.75
)
SCENARIOS = [Scenario("baseline", BASELINE)]
DAY = np.datetime64("2020-07-01T00:00:00", "us")


def days(*numbers: int | None) -> np.ndarray:
    """Days after the first transaction. None has not come."""
    never = np.datetime64("NaT", "us")
    later = [never if n is None else DAY + np.timedelta64(n, "D") for n in numbers]
    return np.array(later, dtype="datetime64[us]")


# The first four are of a cohort that is mature on day 60, and the others of one still open.
RUN = RunPredictions(
    transaction_ids=np.array(["a", "b", "c", "d", "e", "f"]),
    amounts=np.array([100.0, 40.0, 7.0, 9.0, 500.0, 20.0]),
    decisions=np.array(
        [
            Decision.APPROVE,
            Decision.REVIEW,
            Decision.DECLINE,
            Decision.APPROVE,
            Decision.APPROVE,
            Decision.DECLINE,
        ]
    ),
    fraud_known_at=days(5, 20, None, None, 6, None),
    matured_at=days(60, 60, 60, 60, None, None),
)


def test_the_cost_worked_out_by_hand() -> None:
    found = cost_of_run(RUN, SCENARIOS, days(60)[0])
    assert found.costs is not None
    [only] = found.costs
    # The approved fraud of 100, and the quarter that a review misses of the one of 40.
    assert only.cost.false_negatives == pytest.approx(110)
    assert only.cost.false_positives == pytest.approx(15)
    assert only.cost.reviews == pytest.approx(3)
    assert only.cost.total == pytest.approx(128)
    assert only.cost.per_thousand == pytest.approx(32_000)
    # The confirmed fraud of 500 is known, and does not enter the cost of an open cohort.
    assert (found.transactions, found.mature, found.pending) == (6, 4, 1)
    assert found.mature_share == pytest.approx(4 / 6)
    assert found.unknown_share == pytest.approx(1 / 6)


def test_without_a_mature_cohort_there_is_no_cost() -> None:
    before = cost_of_run(RUN, SCENARIOS, days(60)[0] - np.timedelta64(1, "us"))
    assert before.costs is None
    # Confirmed frauds are known before that, one at a time.
    assert (before.mature, before.pending) == (0, 3)
    assert cost_of_run(RUN, SCENARIOS, days(0)[0]).unknown_share == 1


def test_a_label_is_not_used_before_its_time() -> None:
    """A fraud confirmed after the maturity changes only the results of later dates."""
    late = replace(RUN, fraud_known_at=days(5, 20, None, 70, 6, None))
    losses = {}
    for day in (60, 69, 70):
        found = cost_of_run(late, SCENARIOS, days(day)[0])
        assert found.costs is not None
        losses[day] = found.costs[0].cost.false_negatives
    assert losses == pytest.approx({60: 110, 69: 110, 70: 119})


def test_with_every_label_known_it_is_the_cost_of_the_batch() -> None:
    random = np.random.default_rng(3)
    rows = 5000
    labels = random.random(rows) < 0.1
    scores = random.random(rows)
    amounts = random.lognormal(3, 1, rows)
    thresholds = DecisionThresholds(review=0.6, decline=0.9)
    scenarios = one_at_a_time(BASELINE, {"review_cost": [1.0, 5.0], "review_catch_share": [0.5]})
    run = RunPredictions(
        transaction_ids=np.array([f"{number:032x}" for number in range(rows)]),
        amounts=amounts,
        decisions=thresholds.decide(scores),
        fraud_known_at=np.where(labels, days(30), days(None)),
        matured_at=np.repeat(days(60), rows),
    )
    found = cost_of_run(run, scenarios, days(60)[0])
    batch = evaluate_policies(
        [Policy(scenario, thresholds) for scenario in scenarios],
        labels=labels,
        scores=scores,
        amounts=amounts,
    )
    assert found.unknown_share == 0
    assert found.costs is not None
    assert [one.scenario.name for one in found.costs] == [one.scenario for one in batch]
    assert len({one.cost.total for one in found.costs}) == len(scenarios) == 4
    for one, expected in zip(found.costs, batch, strict=True):
        assert one.cost.total == expected.total_cost
        assert one.cost.false_negatives == expected.fraud_loss
        assert one.cost.transactions == expected.transactions


@pytest.mark.parametrize(
    ("field", "value", "problem"),
    [
        ("transaction_ids", np.array(["a", "b", "c", "d", "e", "a"]), "must not repeat"),
        ("transaction_ids", np.array(["a", "b", "c", "d", "e", ""]), "none empty"),
        ("transaction_ids", np.array(["a", "b", "c", "d", "e", None]), "must be texts"),
        ("transaction_ids", np.array([], dtype=str), "at least one"),
        ("transaction_ids", np.array([["a", "b"]]), "at least one"),
        ("amounts", np.array([1.0, 2.0, 3.0, 4.0, np.nan, 6.0]), "must be finite"),
        ("amounts", np.array([1.0, 2.0, 3.0, 4.0, -5.0, 6.0]), "must be finite"),
        ("amounts", np.array([1.0]), "must have one value"),
        # The wrong one is in the open cohort, which no cost would look at.
        ("decisions", np.array([0, 1, 2, 0, 0, 3]), "one valid Decision"),
        ("decisions", np.array([0, 1, 2, 0, 0, np.nan]), "one valid Decision"),
        ("decisions", np.array([0, 1, 2, 0, 0, None]), "one valid Decision"),
        ("decisions", np.array([0, 1, 2]), "one valid Decision"),
        ("fraud_known_at", days(1), "fraud_known_at must have"),
        ("fraud_known_at", np.zeros(6), "fraud_known_at must have"),
        ("matured_at", days(1), "matured_at must have"),
        ("matured_at", np.zeros(6), "matured_at must have"),
    ],
)
def test_a_bad_prediction_is_refused(field: str, value: np.ndarray, problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        replace(RUN, **{field: value})


def test_a_result_needs_a_moment_and_different_scenarios() -> None:
    with pytest.raises(ValueError, match="as_of must be a time"):
        cost_of_run(RUN, SCENARIOS, np.datetime64("NaT", "us"))
    for scenarios in ([], SCENARIOS * 2):
        with pytest.raises(ValueError, match="at least one scenario and no repeated"):
            cost_of_run(RUN, scenarios, days(60)[0])
