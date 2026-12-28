"""One transaction as it travels through the broker. It has no label."""

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd

from fraud_platform.features.history import CardTransaction
from fraud_platform.features.schema import (
    AMOUNT,
    CARD_ID,
    CATEGORIES,
    CATEGORY,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
    TRANSACTION_ID,
    TRANSACTION_TIME,
)

# An allow-list in the order of the fields of TransactionEvent. The card id and the transaction id
# are there to find the history and the repetitions, and are never features.
COLUMNS = (
    TRANSACTION_ID,
    CARD_ID,
    TRANSACTION_TIME,
    AMOUNT,
    CATEGORY,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
)


class EventError(ValueError):
    """The content is not a valid event. Never carries its values."""


@dataclass(frozen=True)
class TransactionEvent:
    transaction_id: str
    card_id: int
    time: datetime
    amount: float
    category: str
    latitude: float
    longitude: float
    merchant_latitude: float
    merchant_longitude: float

    def __post_init__(self) -> None:
        try:
            self.card_transaction()
        except ValueError as error:
            raise EventError(str(error)) from None
        if type(self.category) is not str or self.category not in CATEGORIES:
            raise EventError("The category must be a known one")
        for value, limit in (
            (self.latitude, 90),
            (self.merchant_latitude, 90),
            (self.longitude, 180),
            (self.merchant_longitude, 180),
        ):
            # Written so that NaN is refused too.
            if type(value) is not float or not -limit <= value <= limit:
                raise EventError("Each coordinate must be a float within its limits")

    def card_transaction(self) -> CardTransaction:
        """The part that the history of the card keeps."""
        return CardTransaction(self.transaction_id, self.card_id, self.time, self.amount)


def events_of(transactions: pd.DataFrame) -> list[TransactionEvent]:
    """One event per row, in the same order. Other columns are left out."""
    for column in COLUMNS:
        if column not in transactions.columns:
            raise EventError(f"The transactions have no column {column}")
    # Through numpy, a time in microseconds becomes a datetime. Any other time becomes something
    # that the event refuses, instead of being rounded.
    values = [transactions[column].to_numpy().tolist() for column in COLUMNS]
    return [TransactionEvent(*row) for row in zip(*values, strict=True)]


def encode(event: TransactionEvent) -> bytes:
    """The same event always gives the same bytes, and Python writes floats without loss."""
    values = (
        event.transaction_id,
        event.card_id,
        event.time.isoformat(timespec="microseconds"),
        event.amount,
        event.category,
        event.latitude,
        event.longitude,
        event.merchant_latitude,
        event.merchant_longitude,
    )
    fields = dict(zip(COLUMNS, values, strict=True))
    return json.dumps(fields, separators=(",", ":"), allow_nan=False).encode()


def _without_repetition(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    # JSON would keep the last one in silence.
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise EventError("The event has a repeated field")
    return fields


def _time(text: object) -> datetime:
    try:
        time = datetime.fromisoformat(str(text))
    except ValueError:
        raise EventError("The time of the event is not valid") from None
    # Only what `encode` writes. Other forms could drop digits or have no time of day.
    if time.isoformat(timespec="microseconds") != text:
        raise EventError("The time of the event is not in the format of an event")
    return time


def decode(content: bytes | None) -> TransactionEvent:
    if content is None:
        raise EventError("The event is empty")
    try:
        fields = json.loads(content.decode(), object_pairs_hook=_without_repetition)
    except EventError:
        raise
    except (ValueError, RecursionError):
        raise EventError("The event is not valid JSON") from None
    if type(fields) is not dict or fields.keys() != set(COLUMNS):
        raise EventError("The content does not have the fields of an event")
    fields[TRANSACTION_TIME] = _time(fields[TRANSACTION_TIME])
    return TransactionEvent(*(fields[column] for column in COLUMNS))
