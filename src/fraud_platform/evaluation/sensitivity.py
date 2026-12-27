"""How the decision policy and its cost change with the cost assumptions, see ADR-004."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields, replace

from fraud_platform.evaluation.cost import CostAssumptions


@dataclass(frozen=True)
class Scenario:
    name: str
    assumptions: CostAssumptions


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
