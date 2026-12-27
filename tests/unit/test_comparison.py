"""Expected values are worked out by hand from the assumptions below."""

from dataclasses import FrozenInstanceError
from typing import Any

import numpy as np
import pytest

from fraud_platform.evaluation.comparison import CostComparison, compare_costs
from fraud_platform.evaluation.cost import CostAssumptions, Decision, decision_cost
from fraud_platform.evaluation.metrics import Interval

ASSUMPTIONS = CostAssumptions(
    missed_fraud_loss_share=1.0, review_cost=3.0, declined_good_cost=15.0, review_catch_share=0.75
)
APPROVE, REVIEW, DECLINE = Decision

# The champion costs 100 + 0 on card a and 15 + 13 on card b. The candidate costs 0 + 3 and 15 + 40.
LABELS = np.array([1, 0, 0, 1])
AMOUNTS = np.array([100.0, 10.0, 20.0, 40.0])
CARD_IDS = np.array(["a", "b", "a", "b"])
CHAMPION = np.array([APPROVE, DECLINE, APPROVE, REVIEW])
CANDIDATE = np.array([DECLINE, DECLINE, REVIEW, APPROVE])


def compare(**changes: object) -> CostComparison:
    arguments: dict[str, Any] = {
        "labels": LABELS,
        "amounts": AMOUNTS,
        "card_ids": CARD_IDS,
        "candidate_decisions": CANDIDATE,
        "champion_decisions": CHAMPION,
        "assumptions": ASSUMPTIONS,
        "resamples": 500,
        "seed": 7,
    }
    return compare_costs(**{**arguments, **changes})


def test_totals_and_difference() -> None:
    result = compare()
    assert result.candidate.total == pytest.approx(58)
    assert result.champion.total == pytest.approx(128)
    assert result.difference.estimate == pytest.approx(-70)
    assert result.candidate == decision_cost(LABELS, AMOUNTS, CANDIDATE, ASSUMPTIONS)
    assert result.champion == decision_cost(LABELS, AMOUNTS, CHAMPION, ASSUMPTIONS)


def test_the_interval_resamples_whole_cards() -> None:
    # Card a differs by -97 and card b by 27. Two draws give -194, -70 or 54, half of them -70.
    difference = compare().difference
    assert (difference.lower, difference.upper) == pytest.approx((-194, 54))
    assert difference.undefined_resamples == 0


def test_the_interval_follows_the_confidence() -> None:
    result = compare(confidence=0.2)
    difference = result.difference
    assert (result.confidence, result.resamples) == (0.2, 500)
    assert (difference.lower, difference.upper) == pytest.approx((-70, -70))


def test_the_share_uses_the_champion_total_of_the_whole_sample() -> None:
    share = compare().share_of_champion
    assert share is not None
    assert (share.estimate, share.lower, share.upper) == pytest.approx(
        (-70 / 128, -194 / 128, 54 / 128)
    )


def test_both_models_share_each_resample() -> None:
    # The cards cost very different amounts, but the candidate always adds one review per card.
    result = compare(
        labels=np.array([1, 0, 0, 0]),
        champion_decisions=np.full(4, APPROVE),
        candidate_decisions=np.array([APPROVE, REVIEW, REVIEW, APPROVE]),
    )
    assert result.champion.total == pytest.approx(100)
    assert result.difference == Interval(6.0, 6.0, 6.0, undefined_resamples=0)


def test_equal_models_give_exactly_zero() -> None:
    result = compare(amounts=np.array([0.1, 0.2, 0.3, 0.7]), candidate_decisions=CHAMPION)
    assert result.difference == Interval(0.0, 0.0, 0.0, undefined_resamples=0)
    assert result.share_of_champion == result.difference


def test_swapping_the_models_flips_the_sign() -> None:
    result = compare(confidence=0.9)
    swapped = compare(confidence=0.9, candidate_decisions=CHAMPION, champion_decisions=CANDIDATE)
    assert swapped.difference.estimate == -result.difference.estimate
    assert swapped.difference.lower == pytest.approx(-result.difference.upper)
    assert swapped.difference.upper == pytest.approx(-result.difference.lower)


def test_there_is_no_share_of_a_champion_that_costs_nothing() -> None:
    perfect = np.array([DECLINE, APPROVE, APPROVE, DECLINE])
    result = compare(champion_decisions=perfect)
    assert result.champion.total == 0
    assert result.difference.estimate == pytest.approx(58)
    assert result.share_of_champion is None


def test_the_row_order_does_not_matter() -> None:
    order = np.array([3, 0, 2, 1])
    shuffled = compare(
        labels=LABELS[order],
        amounts=AMOUNTS[order],
        card_ids=CARD_IDS[order],
        candidate_decisions=CANDIDATE[order],
        champion_decisions=CHAMPION[order],
    )
    assert shuffled == compare()


def test_the_seed_decides_the_resamples() -> None:
    few = [compare(resamples=1, seed=seed).difference.lower for seed in range(20)]
    assert few == [compare(resamples=1, seed=seed).difference.lower for seed in range(20)]
    assert set(few) == {-194, -70, 54}


@pytest.mark.parametrize("name", ["candidate", "champion", "difference"])
def test_the_result_cannot_be_changed(name: str) -> None:
    result = compare()
    with pytest.raises(FrozenInstanceError):
        setattr(result, name, None)


@pytest.mark.parametrize("confidence", [0.0, 1.0, 95.0])
def test_confidence_must_be_a_share(confidence: float) -> None:
    with pytest.raises(ValueError, match="confidence must"):
        compare(confidence=confidence)


def test_at_least_one_resample_is_needed() -> None:
    with pytest.raises(ValueError, match="resamples must"):
        compare(resamples=0)


@pytest.mark.parametrize("name", ["candidate_decisions", "champion_decisions"])
@pytest.mark.parametrize(
    "bad", [np.array([0, 1, 2, 3]), np.array([0, 1, 2, np.nan]), np.array([0, 1, 2, 0, 1])]
)
def test_bad_decisions_of_either_model_are_refused(name: str, bad: np.ndarray[Any, Any]) -> None:
    with pytest.raises(ValueError, match="decisions must"):
        compare(**{name: bad})


@pytest.mark.parametrize("missing", [None, np.nan])
def test_missing_card_ids_are_refused(missing: object) -> None:
    with pytest.raises(ValueError, match="card_ids must"):
        compare(card_ids=np.array(["a", "b", "a", missing], dtype=object))


def test_one_card_is_not_enough() -> None:
    with pytest.raises(ValueError, match="two cards"):
        compare(card_ids=np.full(4, "a"))


@pytest.mark.filterwarnings("ignore:overflow", "ignore:invalid value")
@pytest.mark.parametrize("amount", [1.7e308, 6e307])
def test_costs_too_large_to_add_are_refused(amount: float) -> None:
    # Two frauds of 6e307 still fit in a total, but not in a resample that draws card a twice.
    with pytest.raises(ValueError, match="amounts must"):
        compare(
            labels=np.ones(4, dtype=np.int64),
            amounts=np.array([amount, 0.0, amount, 0.0]),
            champion_decisions=np.full(4, DECLINE),
            candidate_decisions=np.full(4, APPROVE),
        )


@pytest.mark.filterwarnings("ignore:overflow", "ignore:invalid value")
def test_an_interval_that_overflows_is_refused() -> None:
    # The resamples give -1.6e308 and 1.6e308. Both fit, but the distance between them does not.
    with pytest.raises(ValueError, match="amounts must"):
        compare(
            labels=np.ones(2, dtype=np.int64),
            amounts=np.full(2, 8e307),
            card_ids=np.array(["a", "b"]),
            champion_decisions=np.array([APPROVE, DECLINE]),
            candidate_decisions=np.array([DECLINE, APPROVE]),
            resamples=2,
            seed=10,
        )


def test_there_is_no_share_of_a_champion_that_costs_almost_nothing() -> None:
    result = compare(
        amounts=np.array([1.0, 0.0, 0.0, 1e-310]),
        champion_decisions=np.array([DECLINE, APPROVE, APPROVE, APPROVE]),
        candidate_decisions=np.full(4, APPROVE),
    )
    assert 0 < result.champion.total < 1e-300
    assert result.difference.estimate == pytest.approx(1)
    assert result.share_of_champion is None
