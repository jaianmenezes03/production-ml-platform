from pathlib import Path
from typing import Any

import pytest
import yaml

from benchmark_service import AROUND
from fraud_platform.evaluation.prediction_cost import (
    Prices,
    Resources,
    hours_per_thousand,
    load_premises,
    price_of,
)

ROOT = Path(__file__).parents[2]
OFFICIAL = ROOT / "configs/prediction-cost.yaml"
POD = Resources(cpus=0.25, memory_gib=0.375)


def write(folder: Path, content: object) -> Path:
    path = folder / "prediction-cost.yaml"
    path.write_text(yaml.safe_dump(content), encoding="utf-8")
    return path


def official() -> dict[str, Any]:
    content: dict[str, Any] = yaml.safe_load(OFFICIAL.read_text(encoding="utf-8"))
    return content


def test_the_example_of_the_decision_gives_the_same_result() -> None:
    """The numbers are the ones worked out by hand in ADR-016."""
    premises = load_premises(OFFICIAL)
    around = list(premises.reserved.values())

    normal = hours_per_thousand([POD] * 2 + around, 3600, 180_000)
    assert normal.cpu_hours == pytest.approx(4.25 / 180)
    assert normal.memory_gib_hours == pytest.approx(3.625 / 180)
    assert price_of(normal, premises.prices) == pytest.approx(0.00128125)

    peak = hours_per_thousand([POD] * 4 + around, 3600, 540_000)
    assert price_of(peak, premises.prices) == pytest.approx(0.259375 / 540)


def test_the_time_is_in_seconds() -> None:
    minute = hours_per_thousand([POD], 60, 3000)
    assert minute.cpu_hours == pytest.approx(0.25 / 60 / 3)
    assert minute.memory_gib_hours == pytest.approx(0.375 / 60 / 3)


def test_cpu_and_memory_have_their_own_price() -> None:
    hours = hours_per_thousand([Resources(cpus=2, memory_gib=3)], 3600, 1000)
    assert price_of(hours, Prices(cpu_hour=5, memory_gib_hour=7)) == pytest.approx(31)


def test_the_premises_are_the_ones_of_the_decision() -> None:
    premises = load_premises(OFFICIAL)
    assert premises.prices == Prices(cpu_hour=0.05, memory_gib_hour=0.005)
    assert premises.reserved == {
        "feast": Resources(cpus=2, memory_gib=1),
        "redis": Resources(cpus=0.5, memory_gib=0.5),
        "redpanda": Resources(cpus=1, memory_gib=1),
        "updater": POD,
    }


def test_the_premises_agree_with_the_files_that_they_name() -> None:
    reserved = load_premises(OFFICIAL).reserved
    for name in ("feast", "redis"):
        assert (reserved[name].cpus, reserved[name].memory_gib * 1024) == AROUND[name]
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    broker = compose["services"]["redpanda"]["command"]
    assert f"--smp={reserved['redpanda'].cpus:g}" in broker
    assert f"--memory={reserved['redpanda'].memory_gib:g}G" in broker
    chart = yaml.safe_load((ROOT / "deploy/fraud-api/values.yaml").read_text(encoding="utf-8"))
    assert chart["resources"]["requests"] == {"cpu": "250m", "memory": "384Mi"}
    assert reserved["updater"] == POD


@pytest.mark.parametrize(
    "place",
    [
        ("prices",),
        ("prices", "cpu_hour"),
        ("prices", "memory_gib_hour"),
        ("reserved",),
        ("reserved", "feast"),
        ("reserved", "redis"),
        ("reserved", "redpanda"),
        ("reserved", "updater"),
        ("reserved", "updater", "cpus"),
        ("reserved", "updater", "memory_gib"),
    ],
)
def test_a_missing_premise_is_an_error(tmp_path: Path, place: tuple[str, ...]) -> None:
    content = official()
    section = content
    for name in place[:-1]:
        section = section[name]
    del section[place[-1]]
    with pytest.raises(ValueError, match="must have exactly these settings"):
        load_premises(write(tmp_path, content))


@pytest.mark.parametrize("value", [None, 0, -1, float("nan"), float("inf"), "0.05", True])
def test_a_premise_without_a_usable_number_is_an_error(tmp_path: Path, value: object) -> None:
    content = official()
    content["prices"]["cpu_hour"] = value
    with pytest.raises(ValueError, match="cpu_hour must be a finite number above zero"):
        load_premises(write(tmp_path, content))


def test_an_unknown_premise_or_an_empty_file_is_an_error(tmp_path: Path) -> None:
    for content in ({**official(), "discount": 0.1}, None):
        with pytest.raises(ValueError, match=r"prediction-cost\.yaml must have exactly"):
            load_premises(write(tmp_path, content))


def test_nothing_held_has_no_cost() -> None:
    with pytest.raises(ValueError, match="held must have at least one service"):
        hours_per_thousand([], 60, 1000)


@pytest.mark.parametrize("predictions", [0, 1000.0, True])
def test_only_a_count_of_answers_has_a_cost(predictions: object) -> None:
    arguments: dict[str, Any] = {"held": [POD], "seconds": 60, "predictions": predictions}
    with pytest.raises(ValueError, match="predictions must be a whole number"):
        hours_per_thousand(**arguments)
