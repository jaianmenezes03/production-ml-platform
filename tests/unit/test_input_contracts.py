"""Rules that every public evaluation function must follow. A new one fails until it has a case."""

import importlib
import inspect
import math
import pkgutil
from collections.abc import Callable, Mapping
from dataclasses import fields, is_dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from fraud_platform import evaluation
from fraud_platform.evaluation import (
    comparison,
    cost,
    gates,
    metrics,
    prediction_cost,
    run_cost,
    sensitivity,
    thresholds,
)

LABELS = np.array([0, 1, 0, 1, 0, 1])
# 0.5 is also just below the threshold, so a rounded comparison gives another answer.
JUST_ABOVE_HALF = float(np.nextafter(0.5, 1))
# float32 values without an exact square, so arithmetic in float32 gives another result.
SCORES = np.array([0.0, 0.5, 1 / 3, 0.7, 0.5, 1.0], dtype=np.float32).astype(np.float64)
AMOUNTS = np.array([10.1, 250.3, 3.7, 80.9, 45.2, 7.0], dtype=np.float32).astype(np.float64)
ASSUMPTIONS = cost.CostAssumptions(
    missed_fraud_loss_share=1.0, review_cost=3.0, declined_good_cost=15.0, review_catch_share=0.75
)
SCORED = {"labels": LABELS, "scores": SCORES, "weights": np.array([1, 2, 1, 1, 3, 1])}
CHECKSUMS = {"train.parquet": "a" * 64, "validation.parquet": "b" * 64}
COST = cost.CostBreakdown(transactions=6, false_negatives=2.0, false_positives=0.0, reviews=6.0)
SCENARIO = sensitivity.Scenario("baseline", ASSUMPTIONS)

CASES: dict[str, tuple[Callable[..., Any], dict[str, Any]]] = {
    "comparison.compare_costs": (
        comparison.compare_costs,
        {
            "labels": LABELS,
            "amounts": AMOUNTS,
            "card_ids": np.array([1.0, 1.0, 2.0, 2.0, 3.0, 3.0]),
            "candidate_decisions": np.array([0, 1, 2, 0, 1, 2]),
            "champion_decisions": np.array([0, 0, 1, 2, 0, 1]),
            "assumptions": ASSUMPTIONS,
            "resamples": 20,
            "seed": 1,
            "confidence": 0.9,
        },
    ),
    "cost.decision_cost": (
        cost.decision_cost,
        {
            "labels": LABELS,
            "amounts": AMOUNTS,
            "decisions": np.array([0, 1, 2, 0, 1, 2]),
            "assumptions": ASSUMPTIONS,
        },
    ),
    "cost.row_costs": (
        cost.row_costs,
        {
            "labels": LABELS,
            "amounts": AMOUNTS,
            "decision": cost.Decision.REVIEW,
            "assumptions": ASSUMPTIONS,
        },
    ),
    "gates.evaluate_gates": (
        gates.evaluate_gates,
        {
            "measured": gates.Measurements(
                official_run=True,
                commit_on_main=True,
                data_checksums=CHECKSUMS,
                current_data_checksums=CHECKSUMS,
                registered_digest="b" * 64,
                stored_digest="b" * 64,
                logged_cost=8.0,
                cost=COST,
                approve_all_cost=cost.CostBreakdown(6, 100.0, 0.0, 0.0),
                has_champion=True,
                comparison=comparison.CostComparison(
                    candidate=COST,
                    champion=COST,
                    difference=metrics.Interval(0.0, -0.125, 0.25, 0),
                    confidence=0.75,
                    resamples=20,
                ),
            ),
            "rules": gates.PromotionRules(
                max_share_of_approve_all=0.125,
                max_interval_share_of_champion=0.0625,
                confidence=0.75,
                resamples=20,
                seed=1,
            ),
        },
    ),
    "gates.load_rules": (
        gates.load_rules,
        {"path": Path(__file__).parents[2] / "configs/promotion.yaml"},
    ),
    "metrics.bootstrap_intervals": (
        metrics.bootstrap_intervals,
        {
            "labels": LABELS,
            "scores": SCORES,
            "card_ids": np.array([1.0, 1.0, 2.0, 2.0, 3.0, 3.0]),
            "metrics": {"brier": metrics.brier_score},
            "resamples": 20,
            "seed": 1,
            "confidence": 0.9,
        },
    ),
    "metrics.brier_score": (metrics.brier_score, SCORED),
    "metrics.calibration_table": (
        metrics.calibration_table,
        {"labels": LABELS, "scores": SCORES, "bins": 3},
    ),
    "metrics.check_labels": (metrics.check_labels, {"labels": LABELS}),
    "metrics.check_values": (metrics.check_values, {"name": "x", "values": SCORES, "rows": 6}),
    "metrics.confusion_counts": (
        metrics.confusion_counts,
        {**SCORED, "threshold": JUST_ABOVE_HALF},
    ),
    "metrics.pr_auc": (metrics.pr_auc, SCORED),
    "metrics.precision": (metrics.precision, {**SCORED, "threshold": JUST_ABOVE_HALF}),
    "metrics.recall": (metrics.recall, {**SCORED, "threshold": JUST_ABOVE_HALF}),
    "metrics.roc_auc": (metrics.roc_auc, SCORED),
    "prediction_cost.hours_per_thousand": (
        prediction_cost.hours_per_thousand,
        {
            "held": [prediction_cost.Resources(cpus=0.25, memory_gib=0.375)],
            "seconds": 60.5,
            "predictions": 3000,
        },
    ),
    "prediction_cost.load_premises": (
        prediction_cost.load_premises,
        {"path": Path(__file__).parents[2] / "configs/prediction-cost.yaml"},
    ),
    "prediction_cost.price_of": (
        prediction_cost.price_of,
        {
            "hours": prediction_cost.ResourceHours(cpu_hours=0.125, memory_gib_hours=0.25),
            "prices": prediction_cost.Prices(cpu_hour=0.5, memory_gib_hour=0.0625),
        },
    ),
    "run_cost.cost_of_run": (
        run_cost.cost_of_run,
        {
            "run": run_cost.RunPredictions(
                transaction_ids=np.array(list("abcdef")),
                amounts=AMOUNTS,
                decisions=np.array([0, 1, 2, 0, 1, 2]),
                fraud_known_at=np.array(["2020-01-02", "NaT"] * 3, dtype="datetime64[us]"),
                matured_at=np.full(6, np.datetime64("2020-03-01", "us")),
            ),
            "scenarios": [SCENARIO],
            "as_of": np.datetime64("2020-03-01", "us"),
        },
    ),
    "sensitivity.choose_policies": (
        sensitivity.choose_policies,
        {
            "scenarios": [SCENARIO],
            "validation_labels": LABELS,
            "validation_scores": SCORES,
            "validation_amounts": AMOUNTS,
        },
    ),
    "sensitivity.evaluate_policies": (
        sensitivity.evaluate_policies,
        {
            "policies": [
                sensitivity.Policy(
                    SCENARIO, thresholds.DecisionThresholds(review=JUST_ABOVE_HALF, decline=1.0)
                )
            ],
            "labels": LABELS,
            "scores": SCORES,
            "amounts": AMOUNTS,
        },
    ),
    "sensitivity.one_at_a_time": (
        sensitivity.one_at_a_time,
        {"baseline": ASSUMPTIONS, "alternatives": {"review_cost": [1.0, 5.0]}},
    ),
    "thresholds.DecisionThresholds": (
        thresholds.DecisionThresholds,
        {"review": 0.25, "decline": 0.5},
    ),
    "thresholds.DecisionThresholds.decide": (
        thresholds.DecisionThresholds(review=JUST_ABOVE_HALF, decline=JUST_ABOVE_HALF).decide,
        {"scores": SCORES},
    ),
    "thresholds.choose_thresholds": (
        thresholds.choose_thresholds,
        {
            "validation_labels": LABELS,
            "validation_scores": SCORES,
            "validation_amounts": AMOUNTS,
            "assumptions": ASSUMPTIONS,
        },
    ),
}


def public_functions() -> set[str]:
    """Functions, and methods that receive something."""
    names = set()
    modules = {
        info.name: importlib.import_module(f"{evaluation.__name__}.{info.name}")
        for info in pkgutil.iter_modules(evaluation.__path__)
    }
    for prefix, module in {"evaluation": evaluation, **modules}.items():
        for name, item in vars(module).items():
            if name.startswith("_") or getattr(item, "__module__", None) != module.__name__:
                continue
            if inspect.isfunction(item):
                names.add(f"{prefix}.{name}")
            elif inspect.isclass(item) and not getattr(item, "_is_protocol", False):
                names.update(
                    f"{prefix}.{name}.{method}"
                    for method, function in vars(item).items()
                    if inspect.isfunction(function)
                    and not method.startswith("_")
                    and len(inspect.signature(function).parameters) > 1
                )
    return names


def broken_inputs() -> list[Any]:
    cases = []
    for name, (_, arguments) in CASES.items():
        arrays = [key for key, value in arguments.items() if isinstance(value, np.ndarray)]
        for key, value in arguments.items():
            broken: dict[str, Any] = {}
            if isinstance(value, float):
                broken["nan"] = math.nan
            # Any seed is good. The type is exact because a Decision is also an integer.
            elif type(value) is int and key != "seed":
                broken |= {"zero": 0, "negative": -1}
            elif isinstance(value, np.ndarray):
                if value.dtype.kind == "f":
                    broken["nan"] = np.where(np.arange(value.size) == 1, math.nan, value)
                    # Any number identifies a card, so infinity is only wrong for quantities.
                    if key != "card_ids":
                        broken["infinite"] = np.where(np.arange(value.size) == 1, math.inf, value)
                else:
                    broken["negative"] = np.where(np.arange(value.size) == 1, -1, value)
                if len(arrays) > 1:
                    broken["short"] = value[:-1]
            cases += [
                pytest.param(name, key, bad, id=f"{name}-{key}-{kind}")
                for kind, bad in broken.items()
            ]
    return cases


def in_single_precision(value: object) -> object:
    """The same numbers in float32, also inside lists, mappings and settings."""
    if isinstance(value, np.ndarray):
        return value.astype(np.float32) if value.dtype.kind == "f" else value
    if isinstance(value, float):
        single = np.float32(value)
        return single if float(single) == value else value
    if isinstance(value, list):
        return [in_single_precision(item) for item in value]
    if isinstance(value, Mapping):
        return {key: in_single_precision(item) for key, item in value.items()}
    if is_dataclass(value) and not isinstance(value, type):
        names = [field.name for field in fields(value)]
        return replace(value, **{name: in_single_precision(getattr(value, name)) for name in names})
    return value


def test_every_public_function_has_a_case() -> None:
    assert public_functions() <= set(CASES)


@pytest.mark.parametrize("name", CASES)
def test_the_cases_are_valid(name: str) -> None:
    function, arguments = CASES[name]
    function(**arguments)


def test_the_smallest_counts_are_accepted() -> None:
    assert len(metrics.calibration_table(LABELS, SCORES, bins=1)) == 1
    function, arguments = CASES["metrics.bootstrap_intervals"]
    assert set(function(**{**arguments, "resamples": 1})) == {"brier"}


@pytest.mark.parametrize(("name", "argument", "bad"), broken_inputs())
def test_bad_input_is_refused(name: str, argument: str, bad: object) -> None:
    function, arguments = CASES[name]
    with pytest.raises(ValueError, match="must"):
        function(**{**arguments, argument: bad})


@pytest.mark.parametrize("name", CASES)
def test_the_number_type_does_not_change_the_result(name: str) -> None:
    function, arguments = CASES[name]
    single = {key: in_single_precision(value) for key, value in arguments.items()}
    # The default text of an array is rounded, and would hide a small difference.
    with np.printoptions(floatmode="unique"):
        assert repr(function(**single)) == repr(function(**arguments))
