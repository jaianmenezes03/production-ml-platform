"""Cost of the decisions that the service gave, from only the labels known at a moment.

A total needs good transactions too, and one is only known to be good when its cohort is mature. So
a transaction of an open cohort never enters the cost, not even a fraud that is already confirmed.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from fraud_platform.evaluation.cost import CostBreakdown, Decision, decision_cost
from fraud_platform.evaluation.metrics import Values, check_values
from fraud_platform.evaluation.sensitivity import Scenario, _check_scenarios


@dataclass(frozen=True, kw_only=True)
class RunPredictions:
    """One row for each prediction. The times are simulated, and NaT is one that has not come.

    `fraud_known_at` is when the confirmation of the fraud arrived. `matured_at` is when the cohort
    of the transaction became mature, by the label policy of Phase 6.
    """

    transaction_ids: NDArray[np.str_]
    amounts: Values
    decisions: NDArray[np.integer[Any]]
    fraud_known_at: NDArray[np.datetime64]
    matured_at: NDArray[np.datetime64]

    def __post_init__(self) -> None:
        ids = self.transaction_ids
        if ids.ndim != 1 or ids.size == 0 or ids.dtype.kind != "U" or (ids == "").any():
            raise ValueError("transaction_ids must be texts, with at least one and none empty")
        if np.unique(ids).size != ids.size:
            raise ValueError("transaction_ids must not repeat, each one has a single prediction")
        check_values("amounts", self.amounts, ids.size)
        decisions = self.decisions
        if (
            decisions.shape != ids.shape
            or decisions.dtype.kind not in "iu"
            or not np.isin(decisions, list(Decision)).all()
        ):
            raise ValueError("decisions must have one valid Decision per transaction")
        for name in ("fraud_known_at", "matured_at"):
            times = getattr(self, name)
            if times.shape != ids.shape or times.dtype.kind != "M":
                raise ValueError(f"{name} must have one time or NaT per transaction")


@dataclass(frozen=True)
class ScenarioCost:
    scenario: Scenario
    cost: CostBreakdown


@dataclass(frozen=True)
class RunCost:
    """`costs` covers only the mature transactions, and is None without any. That is not zero."""

    transactions: int
    mature: int
    pending: int
    costs: tuple[ScenarioCost, ...] | None

    @property
    def mature_share(self) -> float:
        """The part of the run that the cost describes."""
        return self.mature / self.transactions

    @property
    def unknown_share(self) -> float:
        """Without a confirmed fraud, and still too early to say that they are good."""
        return self.pending / self.transactions


def cost_of_run(
    run: RunPredictions, scenarios: Sequence[Scenario], as_of: np.datetime64
) -> RunCost:
    """The decisions are the ones that were given. A scenario only changes what a mistake costs."""
    _check_scenarios(scenarios)
    if np.isnat(as_of):
        raise ValueError("as_of must be a time")
    # A comparison with NaT is false, so what has not come is not known.
    mature = run.matured_at <= as_of
    fraud = run.fraud_known_at <= as_of
    costs = None
    if mature.any():
        costs = tuple(
            ScenarioCost(
                scenario,
                decision_cost(
                    fraud[mature],
                    run.amounts[mature],
                    run.decisions[mature],
                    scenario.assumptions,
                ),
            )
            for scenario in scenarios
        )
    return RunCost(
        transactions=mature.size,
        mature=int(mature.sum()),
        pending=int((~mature & ~fraud).sum()),
        costs=costs,
    )
