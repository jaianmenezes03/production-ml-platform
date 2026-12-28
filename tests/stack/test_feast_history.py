"""The online store on the Feast server of compose.yaml."""

import random
from collections.abc import Iterator
from datetime import datetime, timedelta

import httpx
import pandas as pd
import pytest

from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.online_store import (
    OnlineStore,
    OnlineStoreError,
    StoredHistory,
    load_histories,
)
from fraud_platform.features.schema import AMOUNT, CARD_ID, TRANSACTION_ID, TRANSACTION_TIME

pytestmark = pytest.mark.stack

NOW = datetime(2019, 6, 1, 12)
FEAST = "http://127.0.0.1:6566"
EXACT = datetime(2019, 6, 1, 12, 30, 15, 123457)


def event(name: str, at: datetime, amount: float, card: int) -> CardTransaction:
    return CardTransaction(name, card, at, amount)


def frame(*events: CardTransaction) -> pd.DataFrame:
    return pd.DataFrame(
        {
            TRANSACTION_ID: pd.Series([row.transaction_id for row in events], dtype="str"),
            TRANSACTION_TIME: pd.Series([row.time for row in events], dtype="datetime64[us]"),
            CARD_ID: pd.Series([row.card_id for row in events], dtype="int64"),
            AMOUNT: pd.Series([row.amount for row in events], dtype="float64"),
        }
    )


@pytest.fixture
def real_store() -> Iterator[OnlineStore]:
    """The Feast of compose.yaml."""
    with OnlineStore(FEAST, 15.0) as opened:
        yield opened


@pytest.fixture
def new_card() -> int:
    """Far above the cards of the dataset, which are below 1,000. Tests never delete anything."""
    return random.SystemRandom().randrange(10**12, 2**62)


def test_feast_gives_an_empty_history_to_a_new_card(real_store: OnlineStore, new_card: int) -> None:
    assert real_store.read(new_card) == StoredHistory(CardHistory(new_card), version=0)


def test_feast_keeps_tied_transactions_exactly(real_store: OnlineStore, new_card: int) -> None:
    saved = real_store.read(new_card)
    for name in ("a", "b"):
        saved = real_store.save(saved, saved.history.add(event(name, EXACT, 0.1 + 0.2, new_card)))
    found = real_store.read(new_card)
    assert found.version == 2
    assert found.history.transactions == (
        event("a", EXACT, 0.1 + 0.2, new_card),
        event("b", EXACT, 0.1 + 0.2, new_card),
    )


def test_a_write_dropped_by_feast_is_an_error(real_store: OnlineStore, new_card: int) -> None:
    before = real_store.read(new_card)
    first = real_store.save(before, before.history.add(event("first", EXACT, 0.1 + 0.2, new_card)))
    with pytest.raises(OnlineStoreError, match="not kept"):
        real_store.save(before, before.history.add(event("late", EXACT, 0.1 + 0.2, new_card)))
    assert real_store.read(new_card) == first


def test_a_value_in_feast_that_is_not_a_history_is_refused(
    real_store: OnlineStore, new_card: int
) -> None:
    rows = {
        "card_id": [new_card],
        "history": ["not a history"],
        "event_timestamp": ["1970-01-01T00:00:01Z"],
    }
    httpx.post(
        f"{FEAST}/write-to-online-store",
        json={"feature_view_name": "card_history", "df": rows},
        timeout=15.0,
    ).raise_for_status()
    with pytest.raises(OnlineStoreError, match="not a valid history"):
        real_store.read(new_card)


def test_an_error_of_feast_is_an_error(real_store: OnlineStore) -> None:
    with pytest.raises(OnlineStoreError, match="status 500"):
        real_store.read(2**63)


def test_feast_keeps_a_load_and_a_second_one_changes_nothing(
    real_store: OnlineStore, new_card: int
) -> None:
    # As many transactions as the busiest card has in 30 days, and two older ones.
    times = [NOW - timedelta(days=90), NOW - timedelta(days=80)]
    times += [NOW + timedelta(hours=hour) for hour in range(361)]
    rows = [
        event(f"{owner}-{number}", at, 0.1 * (number + 1), owner)
        for number, at in enumerate(times)
        for owner in (new_card, new_card + 1)
    ]
    transactions = frame(*rows)
    assert load_histories(real_store, transactions) == 2
    assert load_histories(real_store, transactions) == 0
    for owner in (new_card, new_card + 1):
        found = real_store.read(owner)
        assert found.version == 1
        assert found.history.transactions == tuple(row for row in rows if row.card_id == owner)[2:]
