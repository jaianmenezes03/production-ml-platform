import math
from functools import partial
from typing import Any

import numpy as np
import pytest

from fraud_platform.evaluation.metrics import (
    ConfusionCounts,
    bootstrap_intervals,
    brier_score,
    calibration_table,
    confusion_counts,
    pr_auc,
    precision,
    recall,
    roc_auc,
)

LABELS = np.array([1, 0, 1, 0])
SCORES = np.array([0.9, 0.8, 0.7, 0.1])


def test_ranking_metrics_match_hand_computed_values() -> None:
    # Precision is 1 at the first fraud and 2/3 at the second, each worth half of the recall.
    assert pr_auc(LABELS, SCORES) == pytest.approx(0.5 * 1 + 0.5 * 2 / 3)
    # Three of the four fraud and good pairs are in the right order.
    assert roc_auc(LABELS, SCORES) == pytest.approx(3 / 4)


def test_tied_scores_do_not_depend_on_row_order() -> None:
    scores = np.array([0.5, 0.5])
    for labels in (np.array([1, 0]), np.array([0, 1])):
        assert pr_auc(labels, scores) == pytest.approx(0.5)
        assert roc_auc(labels, scores) == pytest.approx(0.5)


def test_threshold_is_inclusive() -> None:
    assert confusion_counts(LABELS, SCORES, threshold=0.7) == ConfusionCounts(
        true_positives=2, false_positives=1, true_negatives=1, false_negatives=0
    )
    assert precision(LABELS, SCORES, threshold=0.7) == pytest.approx(2 / 3)
    assert recall(LABELS, SCORES, threshold=0.75) == pytest.approx(1 / 2)


def test_nan_threshold_is_rejected() -> None:
    for metric in (confusion_counts, precision, recall):
        with pytest.raises(ValueError, match="threshold"):
            metric(LABELS, SCORES, threshold=math.nan)


def test_float32_scores_are_compared_in_full_precision() -> None:
    scores = np.array([0.5, 0.5], dtype=np.float32)
    assert recall(np.array([1, 0]), scores, threshold=0.5) == 1
    assert recall(np.array([1, 0]), scores, threshold=0.5000000000000001) == 0


def test_brier_score_is_the_mean_squared_error() -> None:
    assert brier_score(LABELS, SCORES) == pytest.approx((0.01 + 0.64 + 0.09 + 0.01) / 4)


def test_weights_count_as_repeated_rows() -> None:
    generator = np.random.default_rng(3)
    labels = generator.integers(0, 2, 60)
    scores = generator.integers(0, 10, 60) / 10
    weights = generator.integers(0, 4, 60)
    repeated = np.repeat(labels, weights), np.repeat(scores, weights)
    for metric in (
        pr_auc,
        roc_auc,
        brier_score,
        partial(precision, threshold=0.5),
        partial(recall, threshold=0.5),
    ):
        assert metric(labels, scores, weights) == pytest.approx(metric(*repeated))


@pytest.mark.parametrize("label", [0, 1])
def test_ranking_metrics_are_undefined_with_one_class(label: int) -> None:
    labels = np.full(3, label)
    scores = np.array([0.1, 0.2, 0.3])
    assert math.isnan(pr_auc(labels, scores))
    assert math.isnan(roc_auc(labels, scores))


def test_precision_and_recall_are_undefined_without_a_denominator() -> None:
    assert math.isnan(precision(LABELS, SCORES, threshold=1.0))
    assert math.isnan(recall(np.zeros(4, dtype=np.int64), SCORES, threshold=0.5))


def test_calibration_table_compares_scores_with_fraud_rate() -> None:
    low, high = calibration_table(LABELS, SCORES, bins=2)
    assert (low.lowest_score, low.highest_score, low.transactions) == (0.1, 0.7, 2)
    assert low.mean_score == pytest.approx(0.4)
    assert low.fraud_rate == pytest.approx(0.5)
    assert (high.lowest_score, high.highest_score, high.transactions) == (0.8, 0.9, 2)
    assert high.mean_score == pytest.approx(0.85)
    assert high.fraud_rate == pytest.approx(0.5)


def test_calibration_keeps_tied_scores_in_one_bin() -> None:
    table = calibration_table(np.array([0, 0, 1, 1]), np.full(4, 0.2), bins=4)
    assert [(row.transactions, row.fraud_rate) for row in table] == [(4, 0.5)]


@pytest.mark.parametrize(
    ("labels", "scores", "message"),
    [
        (np.array([0, 2]), np.array([0.1, 0.2]), "labels"),
        (np.array([], dtype=np.int64), np.array([]), "labels"),
        (np.array([[0, 1]]), np.array([0.1, 0.2]), "labels"),
        (np.array([0, 1]), np.array([0.1]), "scores"),
        (np.array([0, 1]), np.array([0.1, np.nan]), "scores"),
        (np.array([0, 1]), np.array([0.1, 1.2]), "scores"),
    ],
)
def test_invalid_input_is_rejected(
    labels: np.ndarray[tuple[int, ...], np.dtype[np.int64]],
    scores: np.ndarray[tuple[int, ...], np.dtype[np.float64]],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        brier_score(labels, scores)


def test_bootstrap_is_repeatable_and_contains_the_estimate() -> None:
    generator = np.random.default_rng(5)
    cards = generator.integers(0, 40, 2000)
    labels = generator.integers(0, 2, 2000)
    scores = np.clip(0.3 * labels + 0.7 * generator.random(2000), 0, 1)
    metrics = {"pr_auc": pr_auc, "roc_auc": roc_auc}
    first = bootstrap_intervals(labels, scores, cards, metrics, resamples=50, seed=1)
    assert first == bootstrap_intervals(labels, scores, cards, metrics, resamples=50, seed=1)
    assert first != bootstrap_intervals(labels, scores, cards, metrics, resamples=50, seed=2)
    for name, metric in metrics.items():
        assert first[name].estimate == metric(labels, scores)
        assert first[name].lower < first[name].estimate < first[name].upper
        assert first[name].undefined_resamples == 0


def test_bootstrap_gains_no_precision_from_more_rows_of_the_same_cards() -> None:
    labels = np.array([1, 0, 1, 0, 0, 1])
    scores = np.array([0.9, 0.2, 0.4, 0.6, 0.1, 0.8])
    cards = np.arange(6)
    metrics = {"brier": brier_score}
    single = bootstrap_intervals(labels, scores, cards, metrics, resamples=200, seed=1)["brier"]
    repeated = bootstrap_intervals(
        np.repeat(labels, 10),
        np.repeat(scores, 10),
        np.repeat(cards, 10),
        metrics,
        resamples=200,
        seed=1,
    )["brier"]
    assert repeated.lower == pytest.approx(single.lower)
    assert repeated.upper == pytest.approx(single.upper)


def test_bootstrap_excludes_and_counts_resamples_with_one_class() -> None:
    # Each card has one class, so a resample is single class when it draws the same card twice.
    labels = np.array([1, 0])
    scores = np.array([0.9, 0.1])
    interval = bootstrap_intervals(
        labels, scores, np.array([7, 8]), {"roc_auc": roc_auc}, resamples=200, seed=1
    )["roc_auc"]
    assert 60 < interval.undefined_resamples < 140
    assert (interval.lower, interval.upper) == (1.0, 1.0)


def test_bootstrap_has_no_bounds_when_no_resample_is_defined() -> None:
    interval = bootstrap_intervals(
        np.array([0, 0]),
        np.array([0.9, 0.1]),
        np.array([7, 8]),
        {"roc_auc": roc_auc},
        resamples=10,
        seed=1,
    )["roc_auc"]
    assert interval.undefined_resamples == 10
    assert math.isnan(interval.lower)
    assert math.isnan(interval.upper)


def test_bootstrap_rejects_input_that_cannot_give_an_interval() -> None:
    metrics = {"brier": brier_score}
    with pytest.raises(ValueError, match="two cards"):
        bootstrap_intervals(LABELS, SCORES, np.zeros(4), metrics, resamples=10, seed=1)
    with pytest.raises(ValueError, match="card_ids"):
        bootstrap_intervals(LABELS, SCORES, np.arange(3), metrics, resamples=10, seed=1)
    with pytest.raises(ValueError, match="resamples"):
        bootstrap_intervals(LABELS, SCORES, np.arange(4), metrics, resamples=0, seed=1)
    with pytest.raises(ValueError, match="confidence"):
        bootstrap_intervals(
            LABELS, SCORES, np.arange(4), metrics, resamples=10, seed=1, confidence=1.0
        )


@pytest.mark.parametrize(
    "card_ids",
    [
        np.array([1.0, 2.0, np.nan, np.nan]),
        np.array([None, None, "a", "b"], dtype=object),
        np.array([1.0, 2.0, 3.0, np.nan], dtype=object),
    ],
)
def test_bootstrap_rejects_missing_cards(card_ids: np.ndarray[tuple[int], np.dtype[Any]]) -> None:
    with pytest.raises(ValueError, match="card_ids must not have missing values"):
        bootstrap_intervals(LABELS, SCORES, card_ids, {"b": brier_score}, resamples=10, seed=1)
