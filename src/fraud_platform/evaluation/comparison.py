"""Cost difference between two models on the same transactions, see ADR-012."""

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
from fraud_platform.evaluation.metrics import (
    Interval,
    Labels,
    Values,
    _check_card_ids,
    _percentile_interval,
)


@dataclass(frozen=True)
class CostComparison:
    """The difference is candidate minus champion, so a negative one favors the candidate."""

    candidate: CostBreakdown
    champion: CostBreakdown
    difference: Interval
    confidence: float
    resamples: int

    @property
    def share_of_champion(self) -> Interval | None:
        """The difference divided by the champion total of the whole sample, which is fixed.

        None if that total is 0 or too small to divide by. The difference in currency still exists.
        """
        total = self.champion.total
        if total == 0:
            return None
        share = Interval(
            estimate=self.difference.estimate / total,
            lower=self.difference.lower / total,
            upper=self.difference.upper / total,
            undefined_resamples=self.difference.undefined_resamples,
        )
        finite = np.isfinite([share.estimate, share.lower, share.upper]).all()
        return share if finite else None


def _costs_per_row(
    labels: Labels,
    amounts: Values,
    decisions: NDArray[np.integer[Any]],
    assumptions: CostAssumptions,
) -> NDArray[np.float64]:
    costs = np.zeros(decisions.size)
    for decision in Decision:
        chosen = decisions == decision
        costs[chosen] = row_costs(labels, amounts, decision, assumptions)[chosen]
    return costs


def compare_costs(
    labels: Labels,
    amounts: Values,
    card_ids: NDArray[Any],
    *,
    candidate_decisions: NDArray[np.integer[Any]],
    champion_decisions: NDArray[np.integer[Any]],
    assumptions: CostAssumptions,
    resamples: int,
    seed: int,
    confidence: float = 0.95,
) -> CostComparison:
    """Percentile interval of the cost difference, from resampling whole cards.

    Both models are compared on the same resamples. Rows have no id here, so the caller must make
    sure that every argument has the same transactions in the same order.
    """
    candidate = decision_cost(labels, amounts, candidate_decisions, assumptions)
    champion = decision_cost(labels, amounts, champion_decisions, assumptions)
    _check_card_ids(card_ids, labels.size)
    if resamples < 1:
        raise ValueError("resamples must be at least 1")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    cards, card_of_row = np.unique(card_ids, return_inverse=True)
    if cards.size < 2:
        raise ValueError("At least two cards are needed to resample by card")

    difference_per_row = _costs_per_row(
        labels, amounts, candidate_decisions, assumptions
    ) - _costs_per_row(labels, amounts, champion_decisions, assumptions)
    # A resample repeats whole cards, so the sum of each card is all that it needs.
    difference_per_card = np.bincount(card_of_row, weights=difference_per_row)
    generator = np.random.default_rng(seed)
    differences = np.array(
        [
            difference_per_card[generator.integers(0, cards.size, cards.size)].sum()
            for _ in range(resamples)
        ]
    )
    difference = _percentile_interval(candidate.total - champion.total, differences, confidence)
    # The interval leaves out resamples that are not a number, so they are checked too.
    bounds = (difference.lower, difference.upper)
    if not np.isfinite([candidate.total, champion.total, *differences, *bounds]).all():
        raise ValueError("amounts must be small enough to add up")
    return CostComparison(
        candidate=candidate,
        champion=champion,
        difference=difference,
        confidence=float(confidence),
        resamples=resamples,
    )
