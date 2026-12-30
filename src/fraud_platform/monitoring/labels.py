"""What was known about each transaction at a moment, by the label policy of ADR-019.

A missing label is not a good transaction. It is pending until its cohort, which is all the
transactions of one day, is mature.
"""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from numpy.typing import NDArray

from fraud_platform.events.labels import LabelEvent

Times = NDArray[np.datetime64]
Flags = NDArray[np.bool_]
_NOT_YET = np.datetime64("NaT", "us")


class LabelError(ValueError):
    """The labels cannot be used like this. Never carries values from the data."""


class LabelState(StrEnum):
    PENDING = "pending"
    CONFIRMED_FRAUD = "confirmed_fraud"
    MATURED_LEGITIMATE = "matured_legitimate"


@dataclass(frozen=True)
class LabelPolicy:
    version: int
    # The share of the frauds confirmed up to each day. A hypothesis, never a measurement.
    confirmed: Mapping[int, float]

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version < 1:
            raise ValueError("version must be a whole number of at least 1")
        if not isinstance(self.confirmed, Mapping) or not self.confirmed:
            raise ValueError("confirmed must have a share for each day")
        day_before, share_before = 0, 0.0
        for day, share in self.confirmed.items():
            if type(day) is not int or day <= day_before:
                raise ValueError("The days of confirmed must be whole numbers, above 0 and growing")
            if type(share) is not float or not share_before < share <= 1:
                raise ValueError("The shares of confirmed must be decimals up to 1.0 and growing")
            day_before, share_before = day, share
        if share_before != 1:
            raise ValueError("The last share of confirmed must be 1.0")

    @property
    def mature_days(self) -> int:
        return max(self.confirmed)


def load_policy(path: Path) -> LabelPolicy:
    content = yaml.safe_load(path.read_text(encoding="utf-8"))
    policy = content.get("policy") if isinstance(content, Mapping) else None
    if not isinstance(policy, Mapping) or policy.keys() != {"version", "confirmed"}:
        raise ValueError(f"policy in {path.name} must have exactly version and confirmed")
    return LabelPolicy(**policy)


@dataclass(frozen=True)
class KnownLabels:
    """One row for each transaction, with only what was known at `as_of`."""

    as_of: datetime
    policy_version: int
    # When the confirmation that counts arrived. NaT without one, or if it was taken back.
    fraud_known_at: Times
    # When the cohort became mature. NaT if it is still open.
    matured_at: Times
    # Labels of transactions that were not given.
    unmatched: int

    @property
    def confirmed(self) -> Flags:
        return ~np.isnat(self.fraud_known_at)

    @property
    def mature(self) -> Flags:
        return ~np.isnat(self.matured_at)

    @property
    def states(self) -> NDArray[np.str_]:
        return np.select(
            [self.confirmed, self.mature],
            [LabelState.CONFIRMED_FRAUD.value, LabelState.MATURED_LEGITIMATE.value],
            LabelState.PENDING.value,
        )

    def official(self, rows: Flags) -> Flags:
        """Which of these rows are frauds, for an official number. Refuses any open cohort.

        A fraud already confirmed in an open cohort is refused too. Alone, it would make the fraud
        rate look higher.
        """
        if rows.dtype != np.bool_ or rows.shape != self.matured_at.shape:
            raise LabelError("rows must have one boolean per transaction")
        if not rows.any():
            raise LabelError("An official number needs at least one transaction")
        still_open = int((rows & ~self.mature).sum())
        if still_open:
            raise LabelError(
                f"{still_open} of {int(rows.sum())} transactions are in a cohort that is not mature"
            )
        return self.confirmed[rows]


def _require_simulated(name: str, time: datetime) -> None:
    # The exact type also refuses NaT.
    if type(time) is not datetime or time.tzinfo is not None:
        raise LabelError(f"{name} must be a datetime without time zone")


def _latest(labels: Iterable[LabelEvent], as_of: datetime) -> dict[str, LabelEvent]:
    """The highest revision of each transaction among the labels that had arrived."""
    seen: dict[str, tuple[object, ...]] = {}
    latest: dict[str, LabelEvent] = {}
    for label in labels:
        if label.known_at > as_of:
            continue
        content = (label.occurred_at, label.known_at, label.status)
        if seen.setdefault(label.event_id, content) != content:
            raise LabelError("Two labels have the same id and other content")
        current = latest.get(label.transaction_id)
        if current is None or label.revision > current.revision:
            latest[label.transaction_id] = label
    return latest


def labels_known(
    transaction_ids: NDArray[np.str_],
    times: Times,
    labels: Iterable[LabelEvent],
    *,
    policy: LabelPolicy,
    as_of: datetime,
    read_until: datetime,
    quarantined_days: Collection[date],
) -> KnownLabels:
    """Give every transaction of each day, or a cohort could look mature too early.

    `read_until` is how far the labels were read, on the simulated clock. A cohort waits for them,
    and also while one of its events is in quarantine. To repeat a measure of the past, give the
    values of that moment. The labels can have later ones, which change nothing.
    """
    _require_simulated("as_of", as_of)
    _require_simulated("read_until", read_until)
    if transaction_ids.ndim != 1 or transaction_ids.size == 0 or transaction_ids.dtype.kind != "U":
        raise LabelError("transaction_ids must be texts, with at least one")
    index = pd.Index(transaction_ids)
    if not index.is_unique:
        raise LabelError("transaction_ids must not repeat")
    if times.shape != transaction_ids.shape or times.dtype != np.dtype("datetime64[us]"):
        raise LabelError("times must have one time in microseconds per transaction")
    if np.isnat(times).any() or (times > np.datetime64(as_of, "us")).any():
        raise LabelError("Every transaction must have a time, and not after as_of")

    latest = list(_latest(labels, as_of).values())
    places = index.get_indexer(pd.Index([label.transaction_id for label in latest], dtype=object))
    fraud_known_at = np.full(times.shape, _NOT_YET)
    for label, place in zip(latest, places, strict=True):
        if place < 0:
            continue
        if np.datetime64(label.occurred_at, "us") < times[place]:
            raise LabelError("A label is older than its transaction")
        if label.status == "confirmed_fraud":
            fraud_known_at[place] = np.datetime64(label.known_at, "us")

    days, cohort = np.unique(times.astype("datetime64[D]"), return_inverse=True)
    last = np.full(days.shape, times.min())
    np.maximum.at(last, cohort, times)
    matured_at = last + np.timedelta64(policy.mature_days, "D")
    waits = np.isin(days, np.array(list(quarantined_days), dtype="datetime64[D]"))
    waits |= matured_at > np.datetime64(min(as_of, read_until), "us")
    matured_at[waits] = _NOT_YET
    return KnownLabels(
        as_of=as_of,
        policy_version=policy.version,
        fraud_known_at=fraud_known_at,
        matured_at=matured_at[cohort],
        unmatched=int((places < 0).sum()),
    )
