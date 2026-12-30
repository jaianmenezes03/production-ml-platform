"""When the label of each simulated fraud arrives, with what can go wrong on its way.

Everything is drawn from the seed and the id of the transaction. So a replay with fewer cards gives
the same labels to the cards that it has.
"""

import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass, fields
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

import pandas as pd
import yaml

from fraud_platform.events.labels import LabelEvent
from fraud_platform.features.schema import IS_FRAUD, TRANSACTION_ID, TRANSACTION_TIME
from fraud_platform.monitoring.labels import LabelPolicy

PRODUCER = "label-replay"
_MICROSECOND = timedelta(microseconds=1)
_DRAWS = 2**53


@dataclass(frozen=True, kw_only=True)
class LabelSimulation:
    """Hypotheses of the simulation, from `configs/labels.yaml`."""

    seed: int
    repeated_share: float
    late_share: float
    late_days: int
    corrected_share: float

    def __post_init__(self) -> None:
        if type(self.seed) is not int or self.seed < 0:
            raise ValueError("seed must be a whole number of at least 0")
        if type(self.late_days) is not int or self.late_days < 1:
            raise ValueError("late_days must be a whole number of at least 1")
        for name in ("repeated_share", "late_share", "corrected_share"):
            share = getattr(self, name)
            # Written so that NaN is refused.
            if type(share) is not float or not 0 <= share <= 1:
                raise ValueError(f"{name} must be a decimal from 0.0 to 1.0")


def load_simulation(path: Path) -> LabelSimulation:
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    simulation = content.get("simulation") if isinstance(content, Mapping) else None
    names = {field.name for field in fields(LabelSimulation)}
    if not isinstance(simulation, Mapping) or simulation.keys() != names:
        raise ValueError(
            f"simulation in {path.name} must have exactly these settings: "
            + ", ".join(sorted(names))
        )
    return LabelSimulation(**simulation)


@dataclass(frozen=True, kw_only=True)
class Arrival:
    """One delivery of a label. The second one of the same label has only a later `at`."""

    at: datetime
    transaction_id: str
    revision: int
    occurred_at: datetime
    known_at: datetime
    status: Literal["confirmed_fraud", "withdrawn"]

    def event(self, sent_at: datetime) -> LabelEvent:
        """`sent_at` is on a real clock, so it is the only part that the seed does not give."""
        return LabelEvent(
            version=1,
            transaction_id=self.transaction_id,
            revision=self.revision,
            occurred_at=self.occurred_at,
            known_at=self.known_at,
            sent_at=sent_at,
            producer=PRODUCER,
            status=self.status,
        )


def _draw(seed: int, transaction_id: str, purpose: str) -> float:
    """A number above 0 and up to 1. Each purpose has its own, independent of the others."""
    digest = hashlib.sha256(f"{seed}/{purpose}/{transaction_id}".encode()).digest()
    return (int.from_bytes(digest[:8]) % _DRAWS + 1) / _DRAWS


def _part(span: timedelta, share: float) -> timedelta:
    """Rounded up, so a share above 0 is never no time at all."""
    return math.ceil(span / _MICROSECOND * share) * _MICROSECOND


def _confirmation_delay(policy: LabelPolicy, draw: float) -> timedelta:
    day_before, share_before = 0, 0.0
    for day, share in policy.confirmed.items():
        if draw <= share:
            inside = (draw - share_before) / (share - share_before)
            return timedelta(days=day_before) + _part(timedelta(days=day - day_before), inside)
        day_before, share_before = day, share
    raise AssertionError("The last share of a policy is 1")


def _arrivals_of(
    transaction_id: str, time: datetime, policy: LabelPolicy, simulation: LabelSimulation
) -> list[Arrival]:
    def draw(purpose: str) -> float:
        return _draw(simulation.seed, transaction_id, purpose)

    confirmed = time + _confirmation_delay(policy, draw("delay"))
    moments: list[tuple[datetime, Literal["confirmed_fraud", "withdrawn"]]] = [
        (confirmed, "confirmed_fraud")
    ]
    if draw("corrected") <= simulation.corrected_share:
        # It ends confirmed, because the data says that it is a fraud.
        left = time + timedelta(days=policy.mature_days) - confirmed
        first, second = sorted((draw("withdrawn"), draw("confirmed-again")))
        moments += [
            (confirmed + _part(left, first), "withdrawn"),
            (confirmed + _part(left, second), "confirmed_fraud"),
        ]

    longest = timedelta(days=simulation.late_days)
    arrivals = []
    for revision, (occurred_at, status) in enumerate(moments, start=1):
        known_at = occurred_at
        if draw(f"late-{revision}") <= simulation.late_share:
            known_at += _part(longest, draw(f"lateness-{revision}"))
        deliveries = [known_at]
        if draw(f"repeated-{revision}") <= simulation.repeated_share:
            deliveries.append(known_at + _part(longest, draw(f"repetition-{revision}")))
        arrivals += [
            Arrival(
                at=at,
                transaction_id=transaction_id,
                revision=revision,
                occurred_at=occurred_at,
                known_at=known_at,
                status=status,
            )
            for at in deliveries
        ]
    return arrivals


def label_arrivals(
    transactions: pd.DataFrame, policy: LabelPolicy, simulation: LabelSimulation
) -> list[Arrival]:
    """In order of arrival. Only a fraud has any, so silence never says that one is good."""
    ids, times, frauds = (
        transactions[column] for column in (TRANSACTION_ID, TRANSACTION_TIME, IS_FRAUD)
    )
    if ids.isna().any() or not ids.is_unique:
        raise ValueError("Every transaction must have an id of its own")
    if times.dtype != "datetime64[us]" or times.isna().any():
        raise ValueError("Every transaction must have a time in microseconds")
    if not frauds.isin([0, 1]).all():
        raise ValueError("Every transaction must be a fraud or not")
    chosen = frauds == 1
    arrivals = [
        arrival
        for transaction_id, time in zip(
            ids[chosen].tolist(), times[chosen].dt.to_pydatetime().tolist(), strict=True
        )
        for arrival in _arrivals_of(transaction_id, time, policy, simulation)
    ]
    # The id breaks ties, so the order never depends on the order of the rows.
    return sorted(arrivals, key=lambda one: (one.at, one.transaction_id, one.revision))
