"""Resources of 1,000 predictions, and what they cost with a simulated price. See ADR-016."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from numbers import Real
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

# Without a reservation of their own, so each one needs a premise. The API has it in its chart.
SERVICES = ("feast", "redis", "redpanda", "updater")


def _positive(name: str, value: object) -> float:
    number = math.nan
    if isinstance(value, Real) and not isinstance(value, bool):
        number = float(value)
    # Written so that NaN is refused.
    if not 0 < number < math.inf:
        raise ValueError(f"{name} must be a finite number above zero")
    return number


def _require_positive_fields(values: "DataclassInstance") -> None:
    for field in fields(values):
        number = _positive(field.name, getattr(values, field.name))
        object.__setattr__(values, field.name, number)


@dataclass(frozen=True, kw_only=True)
class Resources:
    """What a service held on average, either reserved or used."""

    cpus: float
    memory_gib: float

    def __post_init__(self) -> None:
        _require_positive_fields(self)


@dataclass(frozen=True, kw_only=True)
class Prices:
    """Simulated premises, in the currency of the transaction amounts."""

    cpu_hour: float
    memory_gib_hour: float

    def __post_init__(self) -> None:
        _require_positive_fields(self)


@dataclass(frozen=True, kw_only=True)
class PredictionPremises:
    prices: Prices
    reserved: Mapping[str, Resources]


@dataclass(frozen=True, kw_only=True)
class ResourceHours:
    cpu_hours: float
    memory_gib_hours: float

    def __post_init__(self) -> None:
        _require_positive_fields(self)


def hours_per_thousand(
    held: Sequence[Resources], seconds: float, predictions: int
) -> ResourceHours:
    """Give one entry for each pod or service, and only the predictions answered in time."""
    if not held:
        raise ValueError("held must have at least one service")
    if type(predictions) is not int or predictions < 1:
        raise ValueError("predictions must be a whole number of at least 1")
    hours = _positive("seconds", seconds) / 3600
    return ResourceHours(
        cpu_hours=sum(one.cpus for one in held) * hours / predictions * 1000,
        memory_gib_hours=sum(one.memory_gib for one in held) * hours / predictions * 1000,
    )


def price_of(hours: ResourceHours, prices: Prices) -> float:
    return hours.cpu_hours * prices.cpu_hour + hours.memory_gib_hours * prices.memory_gib_hour


def _section(values: object, expected: Sequence[str], place: str) -> Mapping[str, object]:
    if not isinstance(values, Mapping) or values.keys() != set(expected):
        raise ValueError(f"{place} must have exactly these settings: {', '.join(sorted(expected))}")
    return values


def _read[T: "DataclassInstance"](kind: type[T], values: object, place: str) -> T:
    return kind(**_section(values, [field.name for field in fields(kind)], place))


def load_premises(path: Path) -> PredictionPremises:
    text = path.read_text(encoding="utf-8")
    content = _section(yaml.safe_load(text), ["prices", "reserved"], path.name)
    reserved = _section(content["reserved"], SERVICES, "reserved")
    return PredictionPremises(
        prices=_read(Prices, content["prices"], "prices"),
        reserved={name: _read(Resources, reserved[name], name) for name in SERVICES},
    )
