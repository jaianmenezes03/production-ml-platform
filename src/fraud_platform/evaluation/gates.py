"""Gates that a candidate must pass to become the champion, see ADR-012."""

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, fields
from numbers import Real
from pathlib import Path

import yaml

from fraud_platform.evaluation.comparison import CostComparison
from fraud_platform.evaluation.cost import CostBreakdown

# Relative. Adding the same costs in another order changes a total by far less than this.
ROUNDING = 1e-9


@dataclass(frozen=True, kw_only=True)
class PromotionRules:
    """The limits, and the settings of the interval that is compared with them."""

    max_share_of_approve_all: float
    max_interval_share_of_champion: float
    confidence: float
    resamples: int
    seed: int

    def __post_init__(self) -> None:
        for name in ("max_share_of_approve_all", "max_interval_share_of_champion", "confidence"):
            value = _finite(getattr(self, name))
            if value is None or not 0 < value < 1:
                raise ValueError(f"{name} must be a number between 0 and 1")
            object.__setattr__(self, name, value)
        for name, lowest in (("resamples", 1), ("seed", 0)):
            if type(getattr(self, name)) is not int or getattr(self, name) < lowest:
                raise ValueError(f"{name} must be a whole number of at least {lowest}")


@dataclass(frozen=True, kw_only=True)
class Measurements:
    """What was measured about a candidate. None is a value that could not be measured.

    Every cost comes from the validation split. The first champion has no comparison, and
    has_champion must say so, because a comparison that is only missing blocks the candidate.
    """

    official_run: bool | None
    commit_on_main: bool | None
    data_checksums: Mapping[str, str] | None
    current_data_checksums: Mapping[str, str] | None
    registered_digest: str | None
    stored_digest: str | None
    logged_cost: float | None
    cost: CostBreakdown | None
    approve_all_cost: CostBreakdown | None
    has_champion: bool | None
    comparison: CostComparison | None


type GateValue = bool | float | str | dict[str, str] | None


@dataclass(frozen=True, kw_only=True)
class GateResult:
    """A value of None was missing or not finite, so the result can be saved as plain JSON."""

    gate: str
    passed: bool
    value: GateValue
    limit: GateValue
    reason: str


@dataclass(frozen=True)
class GateReport:
    results: tuple[GateResult, ...]

    def __post_init__(self) -> None:
        if [result.gate for result in self.results] != list(_GATES):
            raise ValueError(f"results must have each gate once and in order: {', '.join(_GATES)}")

    @property
    def passed(self) -> bool:
        return all(result.passed for result in self.results)


type _Outcome = tuple[bool, GateValue, GateValue, str]


def _finite(value: object) -> float | None:
    if not isinstance(value, Real) or isinstance(value, bool):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _total(cost: CostBreakdown | None) -> float | None:
    total = None if cost is None else _finite(cost.total)
    return total if total is not None and total >= 0 else None


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _confirmed(value: bool | None, yes: str, no: str) -> _Outcome:
    if value is None:
        return False, None, True, "It was not measured"
    # Any other type, such as the text "false", is not a confirmation.
    return value is True, value is True, True, yes if value is True else no


def _official_run(measured: Measurements, _: PromotionRules) -> _Outcome:
    return _confirmed(
        measured.official_run,
        "The model comes from a finished official run",
        "The model does not come from a finished official run",
    )


def _commit_on_main(measured: Measurements, _: PromotionRules) -> _Outcome:
    return _confirmed(
        measured.commit_on_main,
        "The commit of the run is on main",
        "The commit of the run is not on main",
    )


def _same_data(measured: Measurements, _: PromotionRules) -> _Outcome:
    trained = dict(measured.data_checksums or {})
    current = dict(measured.current_data_checksums or {})
    if (
        not trained
        or not current
        or not all(map(_is_sha256, [*trained.values(), *current.values()]))
    ):
        return False, trained or None, current or None, "A data checksum is missing or not valid"
    if trained != current:
        return False, trained, current, "The model was trained with other data"
    return True, trained, current, "The model was trained with the current data"


def _same_files(measured: Measurements, _: PromotionRules) -> _Outcome:
    stored, registered = measured.stored_digest, measured.registered_digest
    if not _is_sha256(stored) or not _is_sha256(registered):
        return False, stored, registered, "A digest is missing or not valid"
    if stored != registered:
        return False, stored, registered, "The files changed after the registration"
    return True, stored, registered, "The files are the registered ones"


def _same_cost(measured: Measurements, _: PromotionRules) -> _Outcome:
    cost, logged = _total(measured.cost), _finite(measured.logged_cost)
    if cost is None or logged is None:
        return False, cost, logged, "A cost is missing or not valid"
    if not math.isclose(cost, logged, rel_tol=ROUNDING):
        return False, cost, logged, "Scoring again does not give the cost of the run"
    return True, cost, logged, "Scoring again gives the cost of the run"


def _useful(measured: Measurements, rules: PromotionRules) -> _Outcome:
    limit = rules.max_share_of_approve_all
    cost, approve_all = _total(measured.cost), _total(measured.approve_all_cost)
    if measured.cost is None or measured.approve_all_cost is None or cost is None:
        return False, None, limit, "A cost is missing or not valid"
    if measured.cost.transactions != measured.approve_all_cost.transactions:
        return False, None, limit, "The two costs are not from the same transactions"
    share = _finite(cost / approve_all) if approve_all else None
    if share is None:
        return False, None, limit, "The cost of approving everything is zero or not valid"
    if share > limit * (1 + ROUNDING):
        return False, share, limit, "The cost is too close to the cost of approving everything"
    return True, share, limit, "The cost is well below the cost of approving everything"


def _is_first(measured: Measurements) -> bool:
    return measured.has_champion is False and measured.comparison is None


def _comparison(measured: Measurements) -> CostComparison | str:
    """The comparison, or why it cannot be used."""
    comparison = measured.comparison
    if measured.has_champion is not True:
        return "It is not clear if there is a champion"
    if comparison is None:
        return "The comparison with the champion is missing"
    if comparison.candidate != measured.cost:
        return "The comparison used another cost for the candidate"
    if comparison.champion.transactions != comparison.candidate.transactions:
        return "The two costs are not from the same transactions"
    return comparison


def _not_above_champion(measured: Measurements, _: PromotionRules) -> _Outcome:
    cost = _total(measured.cost)
    if _is_first(measured):
        return True, cost, None, "There is no champion to compare with"
    comparison = _comparison(measured)
    if isinstance(comparison, str):
        return False, cost, None, comparison
    champion = _total(comparison.champion)
    if cost is None or champion is None:
        return False, cost, champion, "A cost is missing or not valid"
    if cost > champion * (1 + ROUNDING):
        return False, cost, champion, "The cost is above the champion"
    return True, cost, champion, "The cost is not above the champion"


def _interval_below_limit(measured: Measurements, rules: PromotionRules) -> _Outcome:
    limit = rules.max_interval_share_of_champion
    if _is_first(measured):
        return True, None, limit, "There is no champion to compare with"
    comparison = _comparison(measured)
    if isinstance(comparison, str):
        return False, None, limit, comparison
    share = comparison.share_of_champion
    upper = None if share is None else _finite(share.upper)
    if share is None or upper is None or share.undefined_resamples:
        return False, upper, limit, "The interval is not valid, or the champion cost is zero"
    # Reaching the limit already blocks, so rounding must not take the value below it.
    if not upper < limit * (1 - ROUNDING):
        return False, upper, limit, "The candidate could cost too much more than the champion"
    return True, upper, limit, "The interval ends below the limit"


_GATES: Mapping[str, Callable[[Measurements, PromotionRules], _Outcome]] = {
    "origin.official_run": _official_run,
    "origin.commit_on_main": _commit_on_main,
    "origin.data": _same_data,
    "integrity.files": _same_files,
    "integrity.cost": _same_cost,
    "useful.cost": _useful,
    "not_worse.cost": _not_above_champion,
    "not_worse.interval": _interval_below_limit,
}


def evaluate_gates(measured: Measurements, rules: PromotionRules) -> GateReport:
    """Every gate gives a result, also after one that blocks, so the report shows all problems."""
    results = []
    for gate, check in _GATES.items():
        passed, value, limit, reason = check(measured, rules)
        results.append(
            GateResult(gate=gate, passed=passed, value=value, limit=limit, reason=reason)
        )
    return GateReport(tuple(results))


def load_rules(path: Path) -> PromotionRules:
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    expected = {field.name for field in fields(PromotionRules)}
    if not isinstance(content, Mapping) or content.keys() != expected:
        raise ValueError(
            f"{path.name} must have exactly these settings: {', '.join(sorted(expected))}"
        )
    return PromotionRules(**content)
