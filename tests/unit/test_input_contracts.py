"""Rules that every public evaluation function must follow. A new one fails until it has a case."""

import importlib
import inspect
import math
import pkgutil
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

from fraud_platform import evaluation
from fraud_platform.evaluation import cost, metrics, sensitivity, thresholds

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
SCENARIO = sensitivity.Scenario("baseline", ASSUMPTIONS)

CASES: dict[str, tuple[Callable[..., Any], dict[str, Any]]] = {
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
    single = {
        key: value.astype(np.float32)
        if isinstance(value, np.ndarray) and value.dtype.kind == "f"
        else value
        for key, value in arguments.items()
    }
    # The default text of an array is rounded, and would hide a small difference.
    with np.printoptions(floatmode="unique"):
        assert repr(function(**single)) == repr(function(**arguments))
