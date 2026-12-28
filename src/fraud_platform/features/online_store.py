"""The history of each card in the online store, read and written through the Feast server.

Feast drops a write that is not newer than what it has, and still answers that all went well. So
each history has a version that grows by one with every write, sent as the time of the value, and
every write is read back.

Each card needs a single writer. If two write at once, normally one of them gets an error. Feast
compares and writes in two steps, though, so a write can still be replaced right after it was read
back, and nobody would know. The same can happen to a single writer, if a save that failed stopped
between the two steps and goes on after newer ones.
"""

import asyncio
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import batched
from typing import Any, Self

import httpx
import pandas as pd

from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.schema import AMOUNT, CARD_ID, TRANSACTION_ID, TRANSACTION_TIME

VIEW = "card_history"
KEY = "card_id"
VALUE = "history"
# A version is a whole number of seconds after 1970, which Feast returns exactly. It gives 1970
# itself as the time of a card that was never written.
START = datetime(1970, 1, 1, tzinfo=UTC)
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
# Another type could change a value on the way, such as an amount already rounded to 32 bits.
COLUMN_TYPES = {
    TRANSACTION_ID: "str",
    CARD_ID: "int64",
    TRANSACTION_TIME: "datetime64[us]",
    AMOUNT: "float64",
}


class OnlineStoreError(Exception):
    """The store did not give or keep a history. Never carries values of the data."""


@dataclass(frozen=True)
class StoredHistory:
    """A history and how many times it was written. Zero is a card that the store does not have."""

    history: CardHistory
    version: int

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version < 0:
            raise ValueError("The version must be a whole number from zero")
        if (self.version == 0) != (not self.history.transactions):
            raise ValueError("Only a card that was never written has an empty history")


class OnlineStore:
    """One connection to the Feast server. Not for use by several threads or inside an event loop.

    `seconds` limits each call from start to end. A read is one call, and a save is two.
    Nothing is tried again. Closing can wait for a name lookup that is still running.
    """

    def __init__(self, address: str, seconds: float = 5.0) -> None:
        if not 0 < seconds < float("inf"):
            raise ValueError("The time limit must be positive and finite")
        self._address = address
        self._seconds = seconds
        # The limits of httpx are for each step, so a server that sends a byte at a time could go
        # on for ever. Only a cancelled task stops the whole call.
        self._runner = asyncio.Runner()
        # Without the settings of the machine, which could send the histories through a proxy.
        self._client = httpx.AsyncClient(timeout=seconds, trust_env=False)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._runner.run(self._client.aclose())
        self._runner.close()

    def read(self, card_id: int) -> StoredHistory:
        """An empty history with version zero is a new card. Any doubt is an error."""
        return self.read_many([CardHistory(card_id).card_id])[0]

    def read_many(self, card_ids: Sequence[int]) -> list[StoredHistory]:
        """In the order of the cards, all in one call."""
        body = {"features": [f"{VIEW}:{VALUE}"], "entities": {KEY: list(card_ids)}}
        content = self._call("/get-online-features", body)
        try:
            return _parse(content, card_ids)
        except (KeyError, TypeError, ValueError, RecursionError):
            # The original error could show what was stored.
            raise OnlineStoreError("The store gave an answer that is not a valid history") from None

    def save(self, previous: StoredHistory, history: CardHistory) -> StoredHistory:
        """Write the history that comes after the one that was read. An equal one is not written.

        After an error the write may be there, or still arrive when the store comes back. Read the
        card again and save the same transaction again. A different one could be lost.
        """
        if history.card_id != previous.history.card_id:
            raise ValueError("The history is of another card")
        if history == previous.history:
            return previous
        saved = StoredHistory(history, previous.version + 1)
        self.write_many([saved])
        return saved

    def write_many(self, entries: Sequence[StoredHistory]) -> None:
        """Write and read back, because Feast says nothing about the ones that it drops."""
        cards = [entry.history.card_id for entry in entries]
        rows = {
            KEY: cards,
            VALUE: [_encode(entry.history) for entry in entries],
            "event_timestamp": [_time_of(entry.version) for entry in entries],
        }
        self._call("/write-to-online-store", {"feature_view_name": VIEW, "df": rows})
        if self.read_many(cards) != list(entries):
            raise OnlineStoreError("The write was not kept. Another one may have come first")

    def _call(self, path: str, body: dict[str, Any]) -> bytes:
        try:
            response = self._runner.run(self._post(path, body))
        except (TimeoutError, httpx.TimeoutException):
            raise OnlineStoreError(
                f"The store did not answer within {self._seconds} seconds"
            ) from None
        except (httpx.HTTPError, httpx.InvalidURL):
            raise OnlineStoreError("The store could not be reached") from None
        if response.status_code != httpx.codes.OK:
            # Feast repeats values of the request in the text of its errors.
            raise OnlineStoreError(f"The store answered with status {response.status_code}")
        return response.content

    async def _post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        async with asyncio.timeout(self._seconds):
            return await self._client.post(f"{self._address}{path}", json=body)


def load_histories(store: OnlineStore, transactions: pd.DataFrame, cards_per_call: int = 50) -> int:
    """Store the final history of each card, and return how many cards were written.

    The transactions come in order of time. A card that already has this history is left alone. If
    any has another one, nothing is written, because it may hold later transactions.

    Load before anything else writes. A save that failed a moment ago can still arrive during the
    load, and one of the two would be lost without an error.
    """
    if cards_per_call < 1:
        raise ValueError("Each call needs at least one card")
    histories = _final_histories(transactions)
    missing = []
    different = 0
    for batch in batched(histories, cards_per_call):
        found = store.read_many([history.card_id for history in batch])
        for history, stored in zip(batch, found, strict=True):
            if not stored.version:
                missing.append(StoredHistory(history, 1))
            elif stored.history != history:
                different += 1
    if different:
        raise OnlineStoreError(f"{different} cards already have another history in the store")
    for entries in batched(missing, cards_per_call):
        store.write_many(entries)
    return len(missing)


def _final_histories(transactions: pd.DataFrame) -> list[CardHistory]:
    """The same as adding the transactions one by one, without building every history between."""
    _require_loadable(transactions)
    cards: dict[int, list[CardTransaction]] = {}
    columns = [transactions[name] for name in COLUMN_TYPES]
    for name, card_id, time, amount in zip(*columns, strict=True):
        row = CardTransaction(name, card_id, time.to_pydatetime(), amount)
        cards.setdefault(card_id, []).append(row)
    # What the last transaction does not need, no earlier one did either.
    return [CardHistory(card_id, tuple(rows[:-1])).add(rows[-1]) for card_id, rows in cards.items()]


def _require_loadable(transactions: pd.DataFrame) -> None:
    """Values, also missing ones, are left to `CardTransaction`. The messages never carry them."""
    if not transactions.columns.is_unique:
        raise ValueError("The columns have repeated names")
    for name, kind in COLUMN_TYPES.items():
        if name not in transactions.columns:
            raise ValueError(f"Missing column: {name}")
        if str(transactions[name].dtype) != kind:
            raise ValueError(f"{name} must have the type {kind}")
    if transactions.empty:
        raise ValueError("There are no transactions to load")
    if transactions[TRANSACTION_ID].duplicated().any():
        raise ValueError(f"{TRANSACTION_ID} has repeated values")
    if not transactions[TRANSACTION_TIME].is_monotonic_increasing:
        raise ValueError("The transactions are not in order of time")


def _time_of(version: int) -> str:
    return (START + timedelta(seconds=version)).strftime(TIME_FORMAT)


def _version_of(time: str) -> int:
    version = (datetime.strptime(time, TIME_FORMAT).replace(tzinfo=UTC) - START).total_seconds()
    if _time_of(int(version)) != time:
        raise ValueError("The time is not written as a version")
    return int(version)


def _encode(history: CardHistory) -> str:
    """Floats and times are written with every digit, so they come back the same."""
    rows = [[row.transaction_id, row.time.isoformat(), row.amount] for row in history.transactions]
    return json.dumps(
        {"card_id": history.card_id, "transactions": rows}, separators=(",", ":"), allow_nan=False
    )


def decode_history(card_id: int, text: str) -> CardHistory:
    """The history in the text that Feast keeps. Any other text is a ValueError or a KeyError."""
    rows = json.loads(text)["transactions"]
    if not rows:
        raise ValueError("Only a card that was never written has an empty history")
    history = CardHistory(
        card_id,
        tuple(
            CardTransaction(name, card_id, datetime.fromisoformat(time), amount)
            for name, time, amount in rows
        ),
    )
    # Anything missing, extra, repeated or of another card makes the text different.
    if _encode(history) != text:
        raise ValueError("The history is not written as this module does")
    return history


def _parse(content: bytes, card_ids: Sequence[int]) -> list[StoredHistory]:
    answer = json.loads(content)
    if answer["metadata"]["feature_names"] != [KEY, VALUE]:
        raise ValueError("The answer has other features")
    cards, histories = answer["results"]
    if cards["values"] != list(card_ids):
        raise ValueError("The answer is about other cards")
    if histories["statuses"] != ["PRESENT"] * len(card_ids):
        raise ValueError("The answer has another status")
    values, times = histories["values"], histories["event_timestamps"]
    if type(values) is not list or type(times) is not list:
        raise ValueError("The answer has no lists of values and times")
    rows = zip(card_ids, values, times, strict=True)
    # A card that was never written is a null value at version zero. `StoredHistory` refuses a null
    # at another version, and a value at version zero, because `decode_history` never gives an empty
    # one.
    return [
        StoredHistory(
            CardHistory(card) if text is None else decode_history(card, text), _version_of(time)
        )
        for card, text, time in rows
    ]
