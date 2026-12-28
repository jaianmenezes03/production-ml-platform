import math
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest
from leakage import check_history, check_no_leakage, sample_transactions

from fraud_platform.features.behaviour import build_behaviour_features
from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.schema import AMOUNT, CARD_ID, TRANSACTION_ID, TRANSACTION_TIME

pytestmark = pytest.mark.filterwarnings("error")

NOW = datetime(2019, 6, 1, 12)
STEP = timedelta(microseconds=1)
SECOND = timedelta(seconds=1)
DAY = timedelta(days=1)
WINDOWS = {"1h": timedelta(hours=1), "1d": DAY, "7d": 7 * DAY, "30d": 30 * DAY}


def event(name: str, time: datetime, amount: float = 1.0, card: int = 1) -> CardTransaction:
    return CardTransaction(transaction_id=name, card_id=card, time=time, amount=amount)


def history(*events: CardTransaction) -> CardHistory:
    kept = CardHistory(card_id=1)
    for transaction in events:
        kept = kept.add(transaction)
    return kept


def names(kept: CardHistory) -> list[str]:
    return [transaction.transaction_id for transaction in kept.transactions]


def build_online(transactions: pd.DataFrame) -> pd.DataFrame:
    """Each transaction in order of time, as a stream would send them. Ties keep the row order."""
    histories: dict[int, CardHistory] = {}
    rows = []
    ordered = transactions.sort_values(TRANSACTION_TIME, kind="stable")
    columns = [ordered[name] for name in (TRANSACTION_ID, CARD_ID, TRANSACTION_TIME, AMOUNT)]
    for name, card, time, amount in zip(*columns, strict=True):
        transaction = event(name, time.to_pydatetime(), float(amount), int(card))
        kept = histories.get(transaction.card_id, CardHistory(transaction.card_id))
        rows.append(kept.features_of(transaction))
        histories[transaction.card_id] = kept.add(transaction)
    return pd.concat(rows).set_axis(ordered.index).loc[transactions.index]


def assert_same_as_batch(transactions: pd.DataFrame) -> None:
    pd.testing.assert_frame_equal(
        build_online(transactions), build_behaviour_features(transactions), check_exact=True
    )


@pytest.mark.parametrize("window", WINDOWS.values(), ids=list(WINDOWS))
def test_features_do_not_leak(window: timedelta) -> None:
    check_no_leakage(build_online, sample_transactions(pd.Timedelta(window)))


@pytest.mark.parametrize("label", WINDOWS)
def test_each_window_matches_the_reference(label: str) -> None:
    columns = {
        f"card_count_{label}": "count",
        f"card_amount_sum_{label}": "sum",
        f"card_amount_mean_{label}": "mean",
        "card_seconds_since_last": "seconds_since_last",
    }
    check_history(build_online, pd.Timedelta(WINDOWS[label]), columns)


@pytest.mark.parametrize("days", [20, 400])
def test_random_histories_match_the_batch(days: int) -> None:
    """Many ties in the short period, and many gaps over 30 days in the long one."""
    random = np.random.default_rng(days)
    rows = 300
    steps = random.integers(0, days * 4, rows)
    transactions = pd.DataFrame(
        {
            TRANSACTION_ID: [f"{number:032x}" for number in range(rows)],
            TRANSACTION_TIME: pd.Timestamp("2019-01-01") + pd.to_timedelta(steps * 6, unit="h"),
            CARD_ID: random.choice([9, 2, 5], rows, p=[0.9, 0.07, 0.03]),
            AMOUNT: random.lognormal(3, 2, rows).round(2),
        }
    ).astype({TRANSACTION_TIME: "datetime64[us]"})
    assert transactions.duplicated([CARD_ID, TRANSACTION_TIME]).any()
    assert_same_as_batch(transactions)


def test_new_card_has_no_past() -> None:
    features = CardHistory(card_id=1).features_of(event("a", NOW)).iloc[0]
    assert features["card_count_30d"] == 0
    assert features["card_amount_sum_30d"] == 0
    assert math.isnan(features["card_amount_mean_30d"])
    assert math.isnan(features["card_seconds_since_last"])


def test_tied_transactions_are_both_kept_and_do_not_see_each_other() -> None:
    kept = history(event("a", NOW - SECOND, 2.0), event("b", NOW, 4.0))
    tied = event("c", NOW, 8.0)
    assert kept.features_of(tied).loc[0, "card_amount_sum_1h"] == 2.0
    kept = kept.add(tied)
    assert names(kept) == ["a", "b", "c"]
    assert kept.features_of(event("d", NOW + SECOND)).loc[0, "card_amount_sum_1h"] == 14.0


def test_gap_over_the_longest_window() -> None:
    kept = history(event("a", NOW - 40 * DAY))
    features = kept.features_of(event("b", NOW)).iloc[0]
    assert features["card_count_30d"] == 0
    assert features["card_seconds_since_last"] == 40 * 86400


def test_a_tie_after_a_long_gap_still_knows_the_last_transaction() -> None:
    kept = history(event("a", NOW - 40 * DAY), event("b", NOW))
    features = kept.features_of(event("c", NOW)).iloc[0]
    assert features["card_count_30d"] == 0
    assert features["card_seconds_since_last"] == 40 * 86400


def test_only_what_can_still_be_used_is_kept() -> None:
    edge = NOW - 30 * DAY
    kept = history(event("a", edge - STEP), event("b", edge), event("c", NOW))
    assert names(kept) == ["b", "c"]
    kept = kept.add(event("d", NOW + 50 * DAY))
    assert names(kept) == ["c", "d"]
    assert names(kept.add(event("e", NOW + 51 * DAY))) == ["d", "e"]


def test_repeated_transaction_changes_nothing() -> None:
    first, second = event("a", NOW - 40 * DAY, 2.0), event("b", NOW, 4.0)
    before = history(first)
    after = before.add(second)
    assert after.add(second) == after
    # Older than the latest, but known.
    assert after.add(first) == after
    pd.testing.assert_frame_equal(after.features_of(second), before.features_of(second))


def test_adding_does_not_change_the_earlier_history() -> None:
    before = history(event("a", NOW))
    before.add(event("b", NOW + SECOND))
    assert names(before) == ["a"]


def test_older_transaction_is_refused() -> None:
    kept = history(event("a", NOW - DAY), event("b", NOW))
    late = event("c", NOW - STEP)
    with pytest.raises(ValueError, match="older than the latest"):
        kept.add(late)
    with pytest.raises(ValueError, match="older than the latest"):
        kept.features_of(late)
    # Known, but part of its own past may be gone.
    with pytest.raises(ValueError, match="older than the latest"):
        kept.features_of(kept.transactions[0])


@pytest.mark.parametrize(
    ("transaction", "message"),
    [
        (event("a", NOW, 9.0), "other values"),
        (event("a", NOW + SECOND, 1.0), "other values"),
        (event("b", NOW, card=2), "another card"),
    ],
)
def test_conflicting_transaction_is_refused(transaction: CardTransaction, message: str) -> None:
    kept = history(event("a", NOW))
    with pytest.raises(ValueError, match=message):
        kept.add(transaction)
    with pytest.raises(ValueError, match=message):
        kept.features_of(transaction)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"transaction_id": ""}, "id must be text"),
        ({"transaction_id": None}, "id must be text"),
        ({"card_id": None}, "whole number"),
        ({"card_id": "7"}, "whole number"),
        ({"card_id": True}, "whole number"),
        ({"time": None}, "without a time zone"),
        ({"time": pd.NaT}, "without a time zone"),
        ({"time": pd.Timestamp(NOW)}, "without a time zone"),
        ({"time": NOW.replace(tzinfo=UTC)}, "without a time zone"),
        ({"amount": math.nan}, "positive and finite"),
        ({"amount": math.inf}, "positive and finite"),
        ({"amount": 0.0}, "positive and finite"),
        ({"amount": -987.25}, "positive and finite"),
        ({"amount": "987.25"}, "positive and finite"),
        ({"amount": None}, "positive and finite"),
    ],
)
def test_bad_transaction_is_refused(change: dict[str, Any], message: str) -> None:
    values: dict[str, Any] = {"transaction_id": "a", "card_id": 1, "time": NOW, "amount": 1.0}
    with pytest.raises(ValueError, match=message) as error:
        CardTransaction(**(values | change))
    assert not any(character.isdigit() for character in str(error.value))


@pytest.mark.parametrize(
    ("card_id", "transactions", "message"),
    [
        (1, (event("a", NOW, card=2),), "another card"),
        (1, (event("a", NOW), event("b", NOW - STEP)), "order of time"),
        (1, (event("a", NOW), event("a", NOW)), "repeated transaction"),
    ],
)
def test_bad_history_is_refused(
    card_id: int, transactions: tuple[CardTransaction, ...], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        CardHistory(card_id, transactions)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"card_id": "1"}, "whole number"),
        # The caller could still change a list.
        ({"transactions": [event("a", NOW)]}, "must be a tuple"),
    ],
)
def test_history_of_the_wrong_type_is_refused(change: dict[str, Any], message: str) -> None:
    values: dict[str, Any] = {"card_id": 1, "transactions": ()}
    with pytest.raises(ValueError, match=message):
        CardHistory(**(values | change))


def test_transaction_id_never_reaches_a_library_that_could_show_it() -> None:
    # Valid text in Python that cannot be encoded, and the error of the encoder carries it.
    transaction = event("\ud800", NOW)
    kept = history(transaction)
    assert kept.features_of(transaction).loc[0, "card_count_30d"] == 0


def test_earliest_possible_time_is_accepted() -> None:
    assert names(history(event("a", datetime.min), event("b", datetime.min + DAY))) == ["a", "b"]
