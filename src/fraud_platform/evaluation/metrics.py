"""Classification metrics and confidence intervals resampled by card.

A metric that is undefined for the data, such as recall without frauds, is nan. Every metric takes
optional integer weights that count how many times each row is present.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

type Labels = NDArray[np.bool_] | NDArray[np.integer[Any]]
type Values = NDArray[np.floating[Any]]
type Weights = NDArray[np.integer[Any]]


class Metric(Protocol):
    def __call__(self, labels: Labels, scores: Values, weights: Weights, /) -> float: ...


@dataclass(frozen=True)
class ConfusionCounts:
    true_positives: int
    false_positives: int
    true_negatives: int
    false_negatives: int


@dataclass(frozen=True)
class CalibrationBin:
    lowest_score: float
    highest_score: float
    transactions: int
    mean_score: float
    fraud_rate: float


@dataclass(frozen=True)
class Interval:
    """Percentile interval. Resamples where the metric is undefined are counted and left out."""

    estimate: float
    lower: float
    upper: float
    undefined_resamples: int


def check_labels(labels: Labels) -> NDArray[np.bool_]:
    if labels.ndim != 1 or labels.size == 0:
        raise ValueError("labels must be a one-dimensional array with at least one row")
    if labels.dtype != np.bool_ and not ((labels == 0) | (labels == 1)).all():
        raise ValueError("labels must be 0 for good and 1 for fraud")
    return labels.astype(np.bool_)


def check_values(
    name: str, values: Values, rows: int, maximum: float = math.inf
) -> NDArray[np.float64]:
    if values.shape != (rows,):
        raise ValueError(f"{name} must have one value per label")
    if not (np.isfinite(values) & (values >= 0) & (values <= maximum)).all():
        raise ValueError(f"{name} must be finite and between 0 and {maximum}")
    return values.astype(np.float64)


def _check_card_ids(card_ids: NDArray[Any], rows: int) -> None:
    if card_ids.shape != (rows,):
        raise ValueError("card_ids must have one value per label")
    # Missing numbers and dates differ from themselves, and None only exists in object arrays.
    missing = bool((card_ids != card_ids).any())
    if missing or (card_ids.dtype == np.object_ and any(card is None for card in card_ids)):
        raise ValueError("card_ids must not have missing values, they would become one card")


def _check_weights(weights: Weights | None, rows: int) -> NDArray[np.int64]:
    if weights is None:
        return np.ones(rows, dtype=np.int64)
    if weights.shape != (rows,) or (weights < 0).any():
        raise ValueError("weights must have one count per label, none of them negative")
    return weights.astype(np.int64)


def _cumulative_counts(
    labels: Labels, scores: Values, weights: Weights | None
) -> tuple[NDArray[np.int64], NDArray[np.int64]]:
    """Frauds and good transactions at or above each distinct score, from the highest down."""
    fraud = check_labels(labels)
    score = check_values("scores", scores, fraud.size, maximum=1)
    weight = _check_weights(weights, fraud.size)
    order = np.argsort(-score, kind="stable")
    ranked = score[order]
    group_ends = np.append(np.flatnonzero(ranked[1:] != ranked[:-1]), fraud.size - 1)
    flagged = np.cumsum(weight[order])[group_ends]
    frauds = np.cumsum((weight * fraud)[order])[group_ends]
    return frauds, flagged - frauds


def pr_auc(labels: Labels, scores: Values, weights: Weights | None = None) -> float:
    """Average precision, without interpolation. Undefined unless both classes are present."""
    frauds, good = _cumulative_counts(labels, scores, weights)
    if frauds[-1] == 0 or good[-1] == 0:
        return math.nan
    # Rows with weight zero can leave the first groups empty, and those add no recall.
    precisions = frauds / np.maximum(frauds + good, 1)
    return float(np.sum(np.diff(frauds, prepend=0) * precisions) / frauds[-1])


def roc_auc(labels: Labels, scores: Values, weights: Weights | None = None) -> float:
    """Chance that a fraud scores above a good transaction, where a tie counts as half."""
    frauds, good = _cumulative_counts(labels, scores, weights)
    if frauds[-1] == 0 or good[-1] == 0:
        return math.nan
    frauds_above = np.concatenate(([0], frauds[:-1]))
    area = np.sum(np.diff(good, prepend=0) * (frauds + frauds_above) / 2)
    return float(area / (float(frauds[-1]) * float(good[-1])))


def confusion_counts(
    labels: Labels, scores: Values, weights: Weights | None = None, *, threshold: float
) -> ConfusionCounts:
    """A score equal to the threshold is flagged as fraud."""
    if math.isnan(threshold):
        raise ValueError("threshold must not be nan")
    fraud = check_labels(labels)
    flagged = check_values("scores", scores, fraud.size, maximum=1) >= threshold
    weight = _check_weights(weights, fraud.size)
    return ConfusionCounts(
        true_positives=int(weight[flagged & fraud].sum()),
        false_positives=int(weight[flagged & ~fraud].sum()),
        true_negatives=int(weight[~flagged & ~fraud].sum()),
        false_negatives=int(weight[~flagged & fraud].sum()),
    )


def precision(
    labels: Labels, scores: Values, weights: Weights | None = None, *, threshold: float
) -> float:
    counts = confusion_counts(labels, scores, weights, threshold=threshold)
    flagged = counts.true_positives + counts.false_positives
    return counts.true_positives / flagged if flagged else math.nan


def recall(
    labels: Labels, scores: Values, weights: Weights | None = None, *, threshold: float
) -> float:
    counts = confusion_counts(labels, scores, weights, threshold=threshold)
    frauds = counts.true_positives + counts.false_negatives
    return counts.true_positives / frauds if frauds else math.nan


def brier_score(labels: Labels, scores: Values, weights: Weights | None = None) -> float:
    fraud = check_labels(labels)
    score = check_values("scores", scores, fraud.size, maximum=1)
    weight = _check_weights(weights, fraud.size)
    rows = weight.sum()
    return float(np.sum(weight * (score - fraud) ** 2) / rows) if rows else math.nan


def calibration_table(labels: Labels, scores: Values, bins: int = 10) -> list[CalibrationBin]:
    """Mean score against fraud rate in bins of similar size, from the lowest scores up.

    Fraud is rare, so bins of equal width would leave almost every row in the first one. Equal
    scores share a bin, which can make the table shorter than requested.
    """
    if bins < 1:
        raise ValueError("bins must be at least 1")
    fraud = check_labels(labels)
    score = check_values("scores", scores, fraud.size, maximum=1)
    inner_edges = np.unique(np.quantile(score, np.linspace(0, 1, bins + 1)[1:-1]))
    positions = np.searchsorted(inner_edges, score, side="right")
    table = []
    for position in np.unique(positions):
        members = positions == position
        table.append(
            CalibrationBin(
                lowest_score=float(score[members].min()),
                highest_score=float(score[members].max()),
                transactions=int(members.sum()),
                mean_score=float(score[members].mean()),
                fraud_rate=float(fraud[members].mean()),
            )
        )
    return table


def bootstrap_intervals(
    labels: Labels,
    scores: Values,
    card_ids: NDArray[Any],
    metrics: Mapping[str, Metric],
    *,
    resamples: int,
    seed: int,
    confidence: float = 0.95,
) -> dict[str, Interval]:
    """Percentile intervals from resampling whole cards, since rows of one card are related.

    Every metric is computed on the same resamples.
    """
    fraud = check_labels(labels)
    score = check_values("scores", scores, fraud.size, maximum=1)
    _check_card_ids(card_ids, fraud.size)
    if resamples < 1:
        raise ValueError("resamples must be at least 1")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    # Ranking metrics sort on every call, and a stable sort is much faster on sorted rows.
    order = np.argsort(-score, kind="stable")
    fraud, score = fraud[order], score[order]
    cards, card_of_row = np.unique(card_ids[order], return_inverse=True)
    if cards.size < 2:
        raise ValueError("At least two cards are needed to resample by card")

    generator = np.random.default_rng(seed)
    results: dict[str, list[float]] = {name: [] for name in metrics}
    for _ in range(resamples):
        drawn = generator.integers(0, cards.size, cards.size)
        weights = np.bincount(drawn, minlength=cards.size)[card_of_row]
        for name, metric in metrics.items():
            results[name].append(metric(fraud, score, weights))

    whole_sample = np.ones(fraud.size, dtype=np.int64)
    return {
        name: _percentile_interval(
            metric(fraud, score, whole_sample), np.array(results[name]), confidence
        )
        for name, metric in metrics.items()
    }


def _percentile_interval(
    estimate: float, results: NDArray[np.float64], confidence: float
) -> Interval:
    defined = results[~np.isnan(results)]
    tail = (1 - confidence) / 2
    lower, upper = np.quantile(defined, [tail, 1 - tail]) if defined.size else (math.nan, math.nan)
    return Interval(
        estimate=estimate,
        lower=float(lower),
        upper=float(upper),
        undefined_resamples=int(results.size - defined.size),
    )
