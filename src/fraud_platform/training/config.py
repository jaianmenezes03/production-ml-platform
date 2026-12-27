"""Training settings, read from a YAML file that is versioned with the code."""

from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from fraud_platform.evaluation.cost import CostAssumptions

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


@dataclass(frozen=True, kw_only=True)
class BootstrapSettings:
    resamples: int
    confidence: float


@dataclass(frozen=True, kw_only=True)
class TrainingConfig:
    seed: int
    calibration_percent: int
    models: Mapping[str, Mapping[str, Any]]
    bootstrap: BootstrapSettings
    costs: CostAssumptions
    sensitivity: Mapping[str, list[float]]

    def __post_init__(self) -> None:
        if not 0 < self.calibration_percent < 100:
            raise ValueError("calibration_percent must be between 1 and 99")
        if not self.models:
            raise ValueError("At least one model is required")


def _section[T: "DataclassInstance"](kind: type[T], values: object, place: str) -> T:
    """A misspelled setting must stop the training, not be ignored in silence."""
    expected = {field.name for field in fields(kind)}
    if not isinstance(values, Mapping) or values.keys() != expected:
        raise ValueError(f"{place} must have exactly these settings: {', '.join(sorted(expected))}")
    return kind(**values)


def load_config(path: Path) -> TrainingConfig:
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    if isinstance(content, Mapping):
        content = {
            **content,
            "bootstrap": _section(BootstrapSettings, content.get("bootstrap"), "bootstrap"),
            "costs": _section(CostAssumptions, content.get("costs"), "costs"),
        }
    return _section(TrainingConfig, content, path.name)
