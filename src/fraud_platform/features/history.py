"""The past of one card that the online store keeps, and the features of its next transaction."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

import pandas as pd

from fraud_platform.features.behaviour import WINDOWS, build_behaviour_features
from fraud_platform.features.schema import AMOUNT, CARD_ID, TRANSACTION_ID, TRANSACTION_TIME

LONGEST_WINDOW: timedelta = max(WINDOWS.values()).astype("timedelta64[us]").item()


@dataclass(frozen=True)
class CardTransaction:
    """What the features need from a transaction. Errors never carry its values."""

    transaction_id: str
    card_id: int
    time: datetime
    amount: float

    def __post_init__(self) -> None:
        if type(self.transaction_id) is not str or not self.transaction_id:
            raise ValueError("The transaction id must be text")
        if type(self.card_id) is not int:
            raise ValueError("The card id must be a whole number")
        # The exact type also refuses NaT, and the pandas time, whose nanoseconds would be lost.
        if type(self.time) is not datetime or self.time.tzinfo is not None:
            raise ValueError("The time must be a datetime without a time zone")
        if not isinstance(self.amount, float) or not 0 < self.amount < float("inf"):
            raise ValueError("The amount must be a positive and finite float")


@dataclass(frozen=True)
class CardHistory:
    """Transactions in order of time. A new card has none."""

    card_id: int
    transactions: tuple[CardTransaction, ...] = ()

    def __post_init__(self) -> None:
        if type(self.card_id) is not int:
            raise ValueError("The card id must be a whole number")
        if type(self.transactions) is not tuple:
            raise ValueError("The transactions must be a tuple")
        if any(kept.card_id != self.card_id for kept in self.transactions):
            raise ValueError("The history has a transaction of another card")
        times = [kept.time for kept in self.transactions]
        if times != sorted(times):
            raise ValueError("The history is not in order of time")
        if len({kept.transaction_id for kept in self.transactions}) != len(times):
            raise ValueError("The history has a repeated transaction")

    def add(self, transaction: CardTransaction) -> "CardHistory":
        """The history after a transaction. One that is already there changes nothing."""
        if self._has(transaction):
            return self
        self._require_not_older(transaction)
        return replace(self, transactions=_needed((*self.transactions, transaction)))

    def features_of(self, transaction: CardTransaction) -> pd.DataFrame:
        """One row, with the values that the batch gives. The same before and after `add`."""
        is_kept = self._has(transaction)
        self._require_not_older(transaction)
        rows = self.transactions if is_kept else (*self.transactions, transaction)
        frame = pd.DataFrame(
            {
                # Already known to be unique. Libraries can show the real ones in their errors.
                TRANSACTION_ID: range(len(rows)),
                TRANSACTION_TIME: pd.Series([row.time for row in rows], dtype="datetime64[us]"),
                CARD_ID: [row.card_id for row in rows],
                AMOUNT: [row.amount for row in rows],
            }
        )
        return (
            build_behaviour_features(frame).iloc[[rows.index(transaction)]].reset_index(drop=True)
        )

    def _has(self, transaction: CardTransaction) -> bool:
        if transaction.card_id != self.card_id:
            raise ValueError("The transaction is of another card")
        for kept in self.transactions:
            if kept.transaction_id == transaction.transaction_id:
                if kept != transaction:
                    raise ValueError("The transaction is in the history with other values")
                return True
        return False

    def _require_not_older(self, transaction: CardTransaction) -> None:
        # What an older transaction needs may be gone already.
        if self.transactions and transaction.time < self.transactions[-1].time:
            raise ValueError("The transaction is older than the latest one of the card")


def _needed(transactions: tuple[CardTransaction, ...]) -> tuple[CardTransaction, ...]:
    """What a transaction at the latest time or after it can still use."""
    latest = transactions[-1].time
    # The time since the last transaction has no window. One tied with the latest cannot see the
    # latest, so the moment before it has to stay, however old.
    previous = max((kept.time for kept in transactions if kept.time < latest), default=latest)
    return tuple(
        kept
        for kept in transactions
        if kept.time >= previous or latest - kept.time <= LONGEST_WINDOW
    )
