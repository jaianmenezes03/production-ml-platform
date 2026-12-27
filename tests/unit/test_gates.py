"""Every case starts from a candidate that passes, and changes one thing."""

import json
import math
from dataclasses import asdict, fields, replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml

from fraud_platform.evaluation.comparison import CostComparison
from fraud_platform.evaluation.cost import CostBreakdown
from fraud_platform.evaluation.gates import (
    GateReport,
    GateResult,
    Measurements,
    PromotionRules,
    evaluate_gates,
    load_rules,
)
from fraud_platform.evaluation.metrics import Interval

OFFICIAL = Path(__file__).parents[2] / "configs/promotion.yaml"
RULES = PromotionRules(
    max_share_of_approve_all=0.10,
    max_interval_share_of_champion=0.05,
    confidence=0.95,
    resamples=2000,
    seed=1,
)
GATES = [
    "origin.official_run",
    "origin.commit_on_main",
    "origin.data",
    "integrity.files",
    "integrity.cost",
    "useful.cost",
    "not_worse.cost",
    "not_worse.interval",
]
SHA_A, SHA_B = "a" * 64, "b" * 64
DATA = {"train.parquet": SHA_A, "validation.parquet": SHA_B}


def cost(total: float, transactions: int = 50) -> CostBreakdown:
    return CostBreakdown(transactions, false_negatives=total, false_positives=0.0, reviews=0.0)


def compared(
    candidate: float, champion: float, upper: float, *, rows: int = 50, undefined: int = 0
) -> CostComparison:
    difference = Interval(candidate - champion, -50.0, upper, undefined)
    return CostComparison(
        cost(candidate), cost(champion, rows), difference, confidence=0.95, resamples=2000
    )


# 90 is 9% of 1000 and below the 100 of the champion, and the interval ends at 4%.
GOOD = Measurements(
    official_run=True,
    commit_on_main=True,
    data_checksums=DATA,
    current_data_checksums=DATA,
    registered_digest=SHA_A,
    stored_digest=SHA_A,
    logged_cost=90.0,
    cost=cost(90),
    approve_all_cost=cost(1000),
    has_champion=True,
    comparison=compared(90, 100, 4.0),
)


def report(**changes: object) -> GateReport:
    values: dict[str, Any] = changes
    return evaluate_gates(replace(GOOD, **values), RULES)


def blocked(result: GateReport) -> set[str]:
    return {gate.gate for gate in result.results if not gate.passed}


def one(result: GateReport, gate: str) -> GateResult:
    return next(found for found in result.results if found.gate == gate)


def costing(total: float) -> dict[str, Any]:
    """The same candidate with another cost, measured again everywhere."""
    return {"logged_cost": total, "cost": cost(total), "comparison": compared(total, 100, 4.0)}


def test_a_good_candidate_passes_every_gate() -> None:
    result = report()
    assert result.passed is True
    assert [gate.gate for gate in result.results] == GATES
    assert [(gate.value, gate.limit) for gate in result.results] == [
        (True, True),
        (True, True),
        (DATA, DATA),
        (SHA_A, SHA_A),
        (90.0, 90.0),
        (pytest.approx(0.09), 0.10),
        (90.0, 100.0),
        (pytest.approx(0.04), 0.05),
    ]


@pytest.mark.parametrize(
    ("changes", "gate", "reason"),
    [
        ({"official_run": False}, "origin.official_run", "does not come from a finished"),
        ({"commit_on_main": False}, "origin.commit_on_main", "is not on main"),
        ({"data_checksums": {**DATA, "train.parquet": SHA_B}}, "origin.data", "other data"),
        ({"data_checksums": {**DATA, "test.parquet": SHA_A}}, "origin.data", "other data"),
        ({"stored_digest": SHA_B}, "integrity.files", "changed after"),
        ({"logged_cost": 90.001}, "integrity.cost", "does not give the cost"),
        ({"approve_all_cost": cost(800)}, "useful.cost", "too close"),
        (costing(100.001), "not_worse.cost", "above the champion"),
        ({"comparison": compared(90, 100, 6.0)}, "not_worse.interval", "too much more"),
    ],
)
def test_one_problem_blocks_only_its_gate(changes: dict[str, Any], gate: str, reason: str) -> None:
    changes = {"approve_all_cost": cost(2000), **changes}
    result = report(**changes)
    assert not result.passed
    assert blocked(result) == {gate}
    assert reason in one(result, gate).reason


NOT_WORSE = {"not_worse.cost", "not_worse.interval"}
BLOCKED_WHEN_MISSING = {
    "official_run": {"origin.official_run"},
    "commit_on_main": {"origin.commit_on_main"},
    "data_checksums": {"origin.data"},
    "current_data_checksums": {"origin.data"},
    "registered_digest": {"integrity.files"},
    "stored_digest": {"integrity.files"},
    "logged_cost": {"integrity.cost"},
    "cost": {"integrity.cost", "useful.cost", *NOT_WORSE},
    "approve_all_cost": {"useful.cost"},
    "has_champion": NOT_WORSE,
    "comparison": NOT_WORSE,
}


@pytest.mark.parametrize("name", [field.name for field in fields(Measurements)])
def test_a_missing_value_blocks(name: str) -> None:
    assert blocked(report(**{name: None})) == BLOCKED_WHEN_MISSING[name]


def test_nothing_measured_blocks_every_gate() -> None:
    assert blocked(report(**dict.fromkeys(BLOCKED_WHEN_MISSING))) == set(GATES)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize(
    ("place", "gates"),
    [
        ("logged_cost", {"integrity.cost"}),
        ("cost", {"integrity.cost", "useful.cost", "not_worse.cost", "not_worse.interval"}),
        ("approve_all_cost", {"useful.cost"}),
        ("champion", {"not_worse.cost", "not_worse.interval"}),
        ("upper", {"not_worse.interval"}),
    ],
)
def test_a_number_that_is_not_finite_blocks(place: str, gates: set[str], bad: float) -> None:
    changes: dict[str, dict[str, object]] = {
        "logged_cost": {"logged_cost": bad},
        "cost": {"cost": cost(bad)},
        "approve_all_cost": {"approve_all_cost": cost(bad)},
        "champion": {"comparison": compared(90, bad, 4.0)},
        "upper": {"comparison": compared(90, 100, bad)},
    }
    result = report(**changes[place])
    assert blocked(result) == gates
    # NaN and infinity are not valid JSON, and the report is saved with each attempt.
    json.dumps([asdict(gate) for gate in result.results], allow_nan=False)


def test_a_cost_that_is_not_finite_blocks_even_with_the_same_comparison() -> None:
    result = report(cost=cost(math.inf), comparison=compared(math.inf, math.inf, 4.0))
    assert {"useful.cost", "not_worse.cost", "not_worse.interval"} <= blocked(result)


def test_a_negative_cost_blocks() -> None:
    result = report(**costing(-1))
    assert blocked(result) == {"integrity.cost", "useful.cost", "not_worse.cost"}
    assert one(report(comparison=compared(90, -100, -4.0)), "not_worse.cost").passed is False


@pytest.mark.parametrize("text", ["true", "false", 1])
@pytest.mark.parametrize("name", ["official_run", "commit_on_main"])
def test_only_true_confirms_the_origin(name: str, text: object) -> None:
    assert blocked(report(**{name: text})) == {f"origin.{name}"}


@pytest.mark.parametrize("bad", ["", "A" * 64, "a" * 63, "a" * 64 + "\n"])
def test_equal_checksums_that_are_not_valid_block(bad: str) -> None:
    assert blocked(report(registered_digest=bad, stored_digest=bad)) == {"integrity.files"}
    checksums = {**DATA, "train.parquet": bad}
    same = {"data_checksums": checksums, "current_data_checksums": checksums}
    assert blocked(report(**same)) == {"origin.data"}
    assert blocked(report(data_checksums={}, current_data_checksums={})) == {"origin.data"}


def test_an_invalid_digest_says_so_and_stays_out_of_the_report() -> None:
    for name, other in (("stored_digest", "limit"), ("registered_digest", "value")):
        for bad in (math.nan, ""):
            result = one(report(**{name: bad}), "integrity.files")
            assert (result.passed, getattr(result, other)) == (False, SHA_A)
            assert "missing or not valid" in result.reason
            json.dumps(asdict(result), allow_nan=False)


@pytest.mark.parametrize("name", sorted(DATA))
def test_the_same_part_of_the_data_is_not_enough(name: str) -> None:
    part = {name: DATA[name]}
    assert blocked(report(data_checksums=part, current_data_checksums=part)) == {"origin.data"}


def test_a_run_may_or_may_not_have_opened_the_test_split() -> None:
    every_split = {**DATA, "test.parquet": SHA_A}
    assert report(current_data_checksums=every_split).passed
    assert report(data_checksums=every_split, current_data_checksums=every_split).passed
    changed = {**DATA, "test.parquet": SHA_B}
    result = report(data_checksums=changed, current_data_checksums=every_split)
    assert blocked(result) == {"origin.data"}


def test_a_negative_part_of_a_cost_blocks() -> None:
    for parts in ((100.0, -10.0, 0.0), (-10.0, 100.0, 0.0), (100.0, 0.0, -10.0)):
        hidden = CostBreakdown(50, *parts)
        result = report(cost=hidden, comparison=replace(compared(90, 100, 4.0), candidate=hidden))
        assert blocked(result) == {"integrity.cost", "useful.cost", "not_worse.cost"}


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"confidence": 0.2}, "settings of the rules"),
        ({"resamples": 1}, "settings of the rules"),
        ({"difference": Interval(-10.0, 4.5, 4.0, 0)}, "missing or not valid"),
        ({"difference": Interval(-10.0, math.nan, 4.0, 0)}, "missing or not valid"),
        ({"difference": Interval(-10.0, -math.inf, 4.0, 0)}, "missing or not valid"),
    ],
)
def test_an_interval_that_cannot_be_trusted_blocks(changes: dict[str, Any], reason: str) -> None:
    result = report(comparison=replace(compared(90, 100, 4.0), **changes))
    assert blocked(result) == {"not_worse.interval"}
    assert reason in one(result, "not_worse.interval").reason


@pytest.mark.parametrize("estimate", [math.nan, math.inf, -9.0, -11.0])
def test_an_interval_about_another_difference_blocks(estimate: float) -> None:
    comparison = replace(compared(90, 100, 4.0), difference=Interval(estimate, -50.0, 4.0, 0))
    result = report(comparison=comparison)
    assert blocked(result) == {"not_worse.interval"}
    assert "another difference" in one(result, "not_worse.interval").reason


@pytest.mark.parametrize("parts", [(900.0, 100.0, 0.0), (900.0, 0.0, 100.0)])
def test_approving_everything_only_costs_missed_fraud(parts: tuple[float, float, float]) -> None:
    result = report(approve_all_cost=CostBreakdown(50, *parts))
    assert blocked(result) == {"useful.cost"}
    assert "no reviews and no declines" in one(result, "useful.cost").reason


def test_an_interval_of_one_point_is_valid() -> None:
    point = Interval(-10.0, -10.0, -10.0, 0)
    assert report(comparison=replace(compared(90, 100, 4.0), difference=point)).passed


def test_the_order_of_the_files_does_not_matter() -> None:
    assert report(data_checksums=dict(reversed(DATA.items()))).passed


def test_a_first_champion_needs_every_other_gate() -> None:
    first = {"has_champion": False, "comparison": None}
    result = report(**first)
    assert result.passed
    assert one(result, "not_worse.cost").limit is None
    assert "no champion" in one(result, "not_worse.cost").reason
    assert "no champion" in one(result, "not_worse.interval").reason
    assert blocked(report(**first, approve_all_cost=cost(800))) == {"useful.cost"}


def test_a_comparison_without_a_champion_blocks() -> None:
    assert blocked(report(has_champion=False)) == NOT_WORSE


def test_costs_of_other_transactions_block() -> None:
    assert blocked(report(approve_all_cost=cost(1000, 49))) == {"useful.cost"}
    assert blocked(report(comparison=compared(90, 100, 4.0, rows=49))) == NOT_WORSE
    assert blocked(report(comparison=compared(80, 100, 4.0))) == NOT_WORSE


def test_an_interval_with_undefined_resamples_blocks() -> None:
    result = report(comparison=compared(90, 100, 4.0, undefined=1))
    assert blocked(result) == {"not_worse.interval"}


def test_a_cost_of_zero_to_compare_with_blocks() -> None:
    assert blocked(report(approve_all_cost=cost(0))) == {"useful.cost"}
    free = report(logged_cost=0.0, cost=cost(0), comparison=compared(0, 0, 0.0))
    assert blocked(free) == {"not_worse.interval"}


def test_reaching_the_useful_limit_passes_even_with_rounding() -> None:
    assert report(approve_all_cost=cost(900)).passed
    assert report(approve_all_cost=cost(900 * (1 - 1e-12))).passed
    assert blocked(report(approve_all_cost=cost(900 * (1 - 1e-6)))) == {"useful.cost"}


def test_reaching_the_champion_cost_passes_even_with_rounding() -> None:
    assert report(**costing(100), approve_all_cost=cost(2000)).passed
    assert report(**costing(100 * (1 + 1e-12)), approve_all_cost=cost(2000)).passed
    above = report(**costing(100 * (1 + 1e-6)), approve_all_cost=cost(2000))
    assert blocked(above) == {"not_worse.cost"}


def test_reaching_the_interval_limit_blocks_even_with_rounding() -> None:
    for upper in (5.0, 5 * (1 - 1e-12)):
        assert blocked(report(comparison=compared(90, 100, upper))) == {"not_worse.interval"}
    assert report(comparison=compared(90, 100, 5 * (1 - 1e-6))).passed


def test_the_logged_cost_may_differ_only_by_rounding() -> None:
    assert report(logged_cost=90 * (1 + 1e-12)).passed
    assert blocked(report(logged_cost=90 * (1 + 1e-6))) == {"integrity.cost"}


def test_the_limits_come_from_the_rules() -> None:
    strict = replace(RULES, max_share_of_approve_all=0.08, max_interval_share_of_champion=0.03)
    assert blocked(evaluate_gates(GOOD, strict)) == {"useful.cost", "not_worse.interval"}


def test_a_report_needs_every_gate() -> None:
    results = report().results
    for wrong in ((), results[1:], (*results, results[0])):
        with pytest.raises(ValueError, match="each gate once"):
            GateReport(wrong)


def test_the_official_rules_hold_the_accepted_limits() -> None:
    assert load_rules(OFFICIAL) == PromotionRules(
        max_share_of_approve_all=0.10,
        max_interval_share_of_champion=0.05,
        confidence=0.95,
        resamples=2000,
        seed=20190101,
    )


@pytest.mark.parametrize("name", [field.name for field in fields(PromotionRules)])
def test_a_missing_or_wrong_rule_is_refused(tmp_path: Path, name: str) -> None:
    path = tmp_path / "promotion.yaml"
    content = yaml.safe_load(OFFICIAL.read_text(encoding="utf-8"))
    path.write_text(yaml.safe_dump({k: v for k, v in content.items() if k != name}))
    with pytest.raises(ValueError, match=r"promotion\.yaml must have exactly these settings"):
        load_rules(path)
    for bad in (None, "0.1", True, math.nan, math.inf, -1):
        path.write_text(yaml.safe_dump({**content, name: bad}))
        with pytest.raises(ValueError, match=f"{name} must be"):
            load_rules(path)


@pytest.mark.parametrize(
    ("name", "bad"),
    [
        ("max_share_of_approve_all", 0),
        ("max_share_of_approve_all", 1),
        ("max_interval_share_of_champion", 0),
        ("max_interval_share_of_champion", 1),
        ("confidence", 0),
        ("confidence", 1),
        ("resamples", 0),
        ("resamples", 10.0),
    ],
)
def test_a_rule_at_its_edge_is_refused(name: str, bad: object) -> None:
    changes: dict[str, Any] = {name: bad}
    with pytest.raises(ValueError, match=f"{name} must be"):
        replace(RULES, **changes)


def test_the_smallest_counts_are_accepted() -> None:
    assert replace(RULES, resamples=1, seed=0).resamples == 1


@pytest.mark.parametrize("extra", ["skip_gates: true\n", ""])
def test_another_setting_or_an_empty_file_is_refused(tmp_path: Path, extra: str) -> None:
    path = tmp_path / "promotion.yaml"
    path.write_text(OFFICIAL.read_text(encoding="utf-8") + extra if extra else "")
    with pytest.raises(ValueError, match="must have exactly these settings"):
        load_rules(path)


def test_numpy_numbers_become_plain_numbers() -> None:
    result = report(logged_cost=np.float32(90))
    assert type(one(result, "integrity.cost").limit) is float
