"""How the decision policy and its cost change with the cost assumptions, see ADR-004."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, fields, replace

import numpy as np

from fraud_platform.evaluation.cost import CostAssumptions, Decision, decision_cost
from fraud_platform.evaluation.metrics import Labels, Values, check_labels
from fraud_platform.evaluation.thresholds import DecisionThresholds, choose_thresholds


@dataclass(frozen=True)
class Scenario:
    name: str
    assumptions: CostAssumptions


@dataclass(frozen=True)
class Policy:
    scenario: Scenario
    thresholds: DecisionThresholds

    def __post_init__(self) -> None:
        # In a result, None means that a decision is off. Minus infinity would mean the opposite.
        if self.thresholds.review == -math.inf:
            raise ValueError("thresholds must not be minus infinity, use 0 to reach every score")


@dataclass(frozen=True, kw_only=True)
class ScenarioResult:
    """Totals of one split under one scenario. Fraud loss includes the frauds a review misses."""

    scenario: str
    missed_fraud_loss_share: float
    review_cost: float
    declined_good_cost: float
    review_catch_share: float
    review_threshold: float
    decline_threshold: float
    transactions: int
    total_cost: float
    fraud_loss: float
    false_declines: int
    reviews: int
    approve_all_cost: float

    def to_dict(self) -> dict[str, str | int | float | None]:
        """Ready for plain JSON, which has no infinity. None is a threshold that is off."""
        values = asdict(self)
        for name in ("review_threshold", "decline_threshold"):
            if values[name] == math.inf:
                values[name] = None
        return values


def _check_scenarios(scenarios: Sequence[Scenario]) -> None:
    names = {scenario.name for scenario in scenarios}
    if not names or len(names) != len(scenarios):
        raise ValueError("there must be at least one scenario and no repeated scenario name")


def _scenario_name(assumption: str, value: float) -> str:
    # The full text keeps close values apart, and 5 and 5.0 get the same name.
    return f"{assumption}={str(float(value)).removesuffix('.0')}"


def one_at_a_time(
    baseline: CostAssumptions, alternatives: Mapping[str, Sequence[float]]
) -> list[Scenario]:
    """The baseline, then one scenario per alternative value that differs from it."""
    unknown = set(alternatives) - {field.name for field in fields(CostAssumptions)}
    if unknown:
        raise ValueError(f"alternatives must name known assumptions, not {sorted(unknown)}")
    scenarios = [Scenario("baseline", baseline)]
    for name, values in alternatives.items():
        if not values or len(set(values)) != len(values):
            raise ValueError(f"{name} must have at least one alternative and none repeated")
        for value in values:
            assumptions = replace(baseline, **{name: value})
            if assumptions != baseline:
                scenarios.append(Scenario(_scenario_name(name, value), assumptions))
    return scenarios


def choose_policies(
    scenarios: Sequence[Scenario],
    *,
    validation_labels: Labels,
    validation_scores: Values,
    validation_amounts: Values,
) -> list[Policy]:
    """The cheapest thresholds of each scenario. Never call it with test data."""
    _check_scenarios(scenarios)
    return [
        Policy(
            scenario,
            choose_thresholds(
                validation_labels=validation_labels,
                validation_scores=validation_scores,
                validation_amounts=validation_amounts,
                assumptions=scenario.assumptions,
            ).thresholds,
        )
        for scenario in scenarios
    ]


def evaluate_policies(
    policies: Sequence[Policy], *, labels: Labels, scores: Values, amounts: Values
) -> list[ScenarioResult]:
    """Apply thresholds that are already chosen to any split, without changing them."""
    _check_scenarios([policy.scenario for policy in policies])
    good = ~check_labels(labels)
    approve_all = np.full(good.size, Decision.APPROVE)
    results = []
    for policy in policies:
        assumptions = policy.scenario.assumptions
        decisions = policy.thresholds.decide(scores)
        cost = decision_cost(labels, amounts, decisions, assumptions)
        results.append(
            ScenarioResult(
                scenario=policy.scenario.name,
                **asdict(assumptions),
                review_threshold=policy.thresholds.review,
                decline_threshold=policy.thresholds.decline,
                transactions=cost.transactions,
                total_cost=cost.total,
                fraud_loss=cost.false_negatives,
                false_declines=int((good & (decisions == Decision.DECLINE)).sum()),
                reviews=int((decisions == Decision.REVIEW).sum()),
                approve_all_cost=decision_cost(labels, amounts, approve_all, assumptions).total,
            )
        )
    return results
