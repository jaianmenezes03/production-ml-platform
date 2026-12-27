from pathlib import Path
from typing import Any

import pytest
import yaml

from fraud_platform.evaluation.cost import CostAssumptions
from fraud_platform.training.config import load_config

OFFICIAL = Path(__file__).parents[2] / "configs/training.yaml"


def write(folder: Path, change: dict[str, Any], *, without: str = "") -> Path:
    content = yaml.safe_load(OFFICIAL.read_text(encoding="utf-8")) | change
    content.pop(without, None)
    path = folder / "training.yaml"
    path.write_text(yaml.safe_dump(content), encoding="utf-8")
    return path


def test_official_settings_hold_the_approved_premises() -> None:
    config = load_config(OFFICIAL)
    assert set(config.models) == {"logistic_regression", "xgboost"}
    assert config.costs == CostAssumptions(
        missed_fraud_loss_share=1.0,
        review_cost=3,
        declined_good_cost=15,
        review_catch_share=0.8,
    )
    assert config.sensitivity == {
        "missed_fraud_loss_share": [0.5, 0.75, 1.0],
        "review_cost": [1, 3, 5, 10],
        "declined_good_cost": [5, 15, 30, 50],
        "review_catch_share": [0.6, 0.8, 0.95],
    }


@pytest.mark.parametrize("name", ["seed", "costs", "bootstrap", "sensitivity"])
def test_a_missing_setting_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="must have exactly these settings"):
        load_config(write(tmp_path, {}, without=name))


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"sed": 1}, "training.yaml must have exactly"),
        ({"bootstrap": {"resamples": 1, "confidance": 0.9}}, "bootstrap must have exactly"),
        ({"calibration_percent": 0}, "between 1 and 99"),
        ({"calibration_percent": 100}, "between 1 and 99"),
        ({"models": {}}, "At least one model"),
    ],
)
def test_wrong_settings_are_refused(tmp_path: Path, change: dict[str, Any], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        load_config(write(tmp_path, change))


def test_an_empty_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "training.yaml"
    path.touch()
    with pytest.raises(ValueError, match=r"training\.yaml must have exactly"):
        load_config(path)
