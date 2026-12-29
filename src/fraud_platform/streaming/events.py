"""The rows of a split as events. The contract is in `events`, which the service can import too."""

import pandas as pd

from fraud_platform.events.content import EventError
from fraud_platform.events.transactions import COLUMNS, TransactionEvent, decode, encode

__all__ = ["COLUMNS", "EventError", "TransactionEvent", "decode", "encode", "events_of"]


def events_of(transactions: pd.DataFrame) -> list[TransactionEvent]:
    """One event per row, in the same order. Other columns are left out."""
    for column in COLUMNS:
        if column not in transactions.columns:
            raise EventError(f"The transactions have no column {column}")
    # Through numpy, a time in microseconds becomes a datetime. Any other time becomes something
    # that the event refuses, instead of being rounded.
    values = [transactions[column].to_numpy().tolist() for column in COLUMNS]
    return [TransactionEvent(*row) for row in zip(*values, strict=True)]
