"""Checks that a feature builder never sees more than it could know at the time of a transaction.

A builder that breaks the contract raises AssertionError. Transactions that could not reveal a leak
raise ValueError, because a check that has nothing to compare would always pass.
"""

import math
from collections.abc import Callable, Mapping

import numpy as np
import pandas as pd

from fraud_platform.features.schema import (
    AMOUNT,
    CATEGORIES,
    CATEGORY,
    IS_FRAUD,
    LATITUDE,
    LONGITUDE,
    MERCHANT,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
    TRANSACTION_ID,
    TRANSACTION_TIME,
)

type Builder = Callable[[pd.DataFrame], pd.DataFrame]
type Check = Callable[[Builder, pd.DataFrame], None]

CARD_ID = "card_id"
COORDINATES = (LATITUDE, LONGITUDE, MERCHANT_LATITUDE, MERCHANT_LONGITUDE)
COLUMNS = (
    TRANSACTION_ID,
    TRANSACTION_TIME,
    CARD_ID,
    MERCHANT,
    CATEGORY,
    AMOUNT,
    *COORDINATES,
    IS_FRAUD,
)
ONE_DAY = pd.Timedelta(days=1)


def sample_transactions(window: pd.Timedelta = ONE_DAY) -> pd.DataFrame:
    """Handmade transactions, unsorted, with ties and events exactly on the edges of the window."""
    if window < pd.Timedelta(minutes=1):
        raise ValueError("The window must have at least one minute")
    second = pd.Timedelta(seconds=1)
    # A Friday night at the end of a month, so hour, weekday and month all change in the sample.
    start = pd.Timestamp("2019-05-31 22:30:00")
    events = [
        # Card, time after the start, merchant, category, fraud.
        (7, window, "north", "travel", 0),
        (3, window * 2, "south", "home", 0),
        (7, window * 4, "north", "home", 1),
        (7, window - second, "east", "travel", 1),
        (3, window, "north", "travel", 1),
        (7, pd.Timedelta(0), "north", "home", 0),
        (12, pd.Timedelta(days=7, hours=14), "south", "travel", 0),
        (7, window, "south", "home", 1),
        (3, window * 1.5, "south", "travel", 0),
        (7, window + second, "north", "travel", 0),
        (3, window, "south", "home", 0),
        (7, window * 5, "north", "travel", 0),
    ]
    rows = [
        (
            f"{position:032x}",
            start + elapsed,
            card,
            merchant,
            category,
            # Powers of two. The sum of any group of events tells exactly which ones were used.
            float(2**position),
            30.0 + card,
            -90.0 - card,
            30.0 + card + position / 16,
            -90.0 - card - position / 32,
            is_fraud,
        )
        for position, (card, elapsed, merchant, category, is_fraud) in enumerate(events)
    ]
    # Neither the position nor the index follows the clock.
    index = [40, 12, 31, 8, 27, 19, 3, 36, 22, 5, 15, 44]
    sample = pd.DataFrame(rows, columns=list(COLUMNS), index=index)
    return sample.astype(
        {
            TRANSACTION_ID: "str",
            TRANSACTION_TIME: "datetime64[us]",
            CARD_ID: "int64",
            MERCHANT: "str",
            CATEGORY: "str",
            IS_FRAUD: "Int64",
        }
    )


def card_history(transactions: pd.DataFrame, window: pd.Timedelta) -> pd.DataFrame:
    """Slow reference. An event counts when it is in [t - window, t) and on the same card."""
    if not window > pd.Timedelta(0):
        raise ValueError("The window must be positive")
    events = list(
        zip(
            transactions[CARD_ID],
            transactions[TRANSACTION_TIME],
            transactions[AMOUNT].astype(float),
            strict=True,
        )
    )
    rows = []
    for card, time, _ in events:
        amounts = []
        last_time = None
        for other_card, other_time, other_amount in events:
            if other_card != card or other_time >= time:
                continue
            if other_time >= time - window:
                amounts.append(other_amount)
            if last_time is None or other_time > last_time:
                last_time = other_time
        total = math.fsum(amounts)
        rows.append(
            {
                "count": len(amounts),
                "sum": total,
                "mean": total / len(amounts) if amounts else math.nan,
                # Not limited to the window.
                "seconds_since_last": (
                    math.nan if last_time is None else (time - last_time).total_seconds()
                ),
            }
        )
    return pd.DataFrame(rows, index=transactions.index)


def assert_same_values(
    actual: pd.DataFrame, expected: pd.DataFrame, reason: str, *, exact: bool = False
) -> None:
    """Missing equals missing. The tolerance is relative to each value, so zero must be exact."""
    # Most comparisons end here, and this is much faster than the detailed one.
    if actual.equals(expected):
        return
    try:
        if exact:
            pd.testing.assert_frame_equal(actual, expected, check_exact=True)
            return
        pd.testing.assert_index_equal(actual.columns, expected.columns)
        for name in expected.columns:
            is_single = "float32" in {
                str(frame[name].dtype).lower() for frame in (actual, expected)
            }
            pd.testing.assert_series_equal(
                actual[name],
                expected[name],
                check_dtype=False,
                check_exact=False,
                rtol=1e-6 if is_single else 1e-9,
                atol=0,
            )
    except AssertionError as error:
        raise AssertionError(f"The features do not match {reason}\n{error}") from error


def _require(condition: bool, problem: str) -> None:
    if not condition:
        raise ValueError(f"These transactions cannot be used, {problem}")


def _require_valid(transactions: pd.DataFrame) -> None:
    # A column outside the contract would never be altered, so a leak through it would be missed.
    _require(
        sorted(transactions.columns) == sorted(COLUMNS), f"the columns must be {', '.join(COLUMNS)}"
    )
    _require(len(transactions) > 0, "there are none")
    _require(transactions.index.is_unique, "the index has repeated labels")
    _require(transactions[TRANSACTION_ID].is_unique, "a transaction id is repeated")
    _require(not transactions.isna().to_numpy().any(), "there are missing values")
    numbers = transactions[[AMOUNT, *COORDINATES]].to_numpy(dtype=float)
    _require(bool(np.isfinite(numbers).all()), "there are infinite numbers")
    _require(bool(transactions[IS_FRAUD].isin((0, 1)).all()), "a label is not 0 or 1")


def _build(builder: Builder, transactions: pd.DataFrame) -> pd.DataFrame:
    # The copy keeps a builder that changes its input from disturbing the other checks.
    features = builder(transactions.copy())
    assert len(features.columns) > 0, "The builder returned no columns"
    assert features.columns.is_unique, "The builder returned repeated columns"
    assert features.index.equals(transactions.index), "The builder changed the rows or their index"
    return features


def _build_all(builder: Builder, transactions: pd.DataFrame) -> pd.DataFrame:
    features = _build(builder, transactions)
    for name in features.columns:
        # Checks compare values, so a constant would pass all of them without proving anything.
        is_constant = features[name].nunique(dropna=False) == 1
        assert not is_constant, f"Feature {name} is constant or always missing"
    return features


def _altered(transactions: pd.DataFrame) -> pd.DataFrame:
    """Give every row other valid values, and keep its card and time."""
    next_category = dict(zip(CATEGORIES, CATEGORIES[1:] + CATEGORIES[:1], strict=True))
    return transactions.assign(
        **{
            TRANSACTION_ID: transactions[TRANSACTION_ID].str[::-1],
            MERCHANT: transactions[MERCHANT] + " altered",
            CATEGORY: transactions[CATEGORY].map(next_category),
            AMOUNT: transactions[AMOUNT] * 3 + 1000,
            **{name: -transactions[name] for name in COORDINATES},
            IS_FRAUD: 1 - transactions[IS_FRAUD],
        }
    )


def _check_hidden(
    builder: Builder,
    transactions: pd.DataFrame,
    altered: pd.DataFrame,
    expected: pd.DataFrame,
    hidden: "pd.Series[bool]",
    compared: "pd.Series[bool]",
    name: str,
) -> None:
    visible = transactions[~hidden]
    changed = pd.concat([visible, altered[hidden]]).loc[transactions.index]
    for action, variant in (("removing", visible), ("changing", changed)):
        features = _build(builder, variant)
        assert_same_values(
            features[compared.loc[variant.index]],
            expected[compared],
            f"the original ones after {action} {name}",
        )


def check_output(builder: Builder, transactions: pd.DataFrame) -> None:
    """One row per input row, same index, and columns that hold information."""
    _require_valid(transactions)
    _build_all(builder, transactions)


def check_input_unchanged(builder: Builder, transactions: pd.DataFrame) -> None:
    _require_valid(transactions)
    _build_all(builder, transactions)
    received = transactions.copy()
    builder(received)
    try:
        pd.testing.assert_frame_equal(received, transactions, check_exact=True)
    except AssertionError as error:
        raise AssertionError(f"The builder modified its input\n{error}") from error


def check_future(builder: Builder, transactions: pd.DataFrame) -> None:
    _require_valid(transactions)
    times = transactions[TRANSACTION_TIME]
    _require(
        bool((transactions.groupby(CARD_ID)[TRANSACTION_TIME].nunique() > 1).any()),
        "no card has events at different times",
    )
    expected = _build_all(builder, transactions)
    altered = _altered(transactions)
    for time in times.drop_duplicates().sort_values().iloc[:-1]:
        future = times > time
        _check_hidden(builder, transactions, altered, expected, future, ~future, "future events")


def check_same_time(builder: Builder, transactions: pd.DataFrame) -> None:
    _require_valid(transactions)
    _require(
        bool(transactions.duplicated([CARD_ID, TRANSACTION_TIME]).any()),
        "no card has two events at the same time",
    )
    expected = _build_all(builder, transactions)
    times = transactions[TRANSACTION_TIME]
    altered = _altered(transactions)
    for label in transactions.index[times.duplicated(keep=False)]:
        is_row = pd.Series(transactions.index == label, index=transactions.index)
        others = (times == times[label]) & ~is_row
        _check_hidden(
            builder, transactions, altered, expected, others, is_row, "events at the same timestamp"
        )


def check_other_cards(builder: Builder, transactions: pd.DataFrame) -> None:
    _require_valid(transactions)
    _require(transactions[CARD_ID].nunique() > 1, "there is only one card")
    expected = _build_all(builder, transactions)
    altered = _altered(transactions)
    for card in transactions[CARD_ID].unique():
        own = transactions[CARD_ID] == card
        _check_hidden(builder, transactions, altered, expected, ~own, own, "events of other cards")


def check_labels(builder: Builder, transactions: pd.DataFrame) -> None:
    _require_valid(transactions)
    expected = _build_all(builder, transactions)
    labels = transactions[IS_FRAUD]
    # A feature that combines labels can survive any one of these, but not all of them.
    changes = [
        ("flipping every label", 1 - labels),
        ("clearing every label", labels * 0),
        ("setting every label", labels * 0 + 1),
        *(
            (f"flipping the label of row {row}", labels.mask(labels.index == row, 1 - labels))
            for row in labels.index
        ),
    ]
    for action, changed in changes:
        features = _build(builder, transactions.assign(**{IS_FRAUD: changed}))
        # Every other input is the same, so not even rounding can explain a difference.
        assert_same_values(features, expected, f"the original ones after {action}", exact=True)


def check_row_order(builder: Builder, transactions: pd.DataFrame) -> None:
    _require_valid(transactions)
    _require(bool(transactions[CARD_ID].duplicated().any()), "no card has several events")
    expected = _build_all(builder, transactions)
    orders = [
        # Reversing swaps every pair of tied events. The shuffle may leave them in place, and finds
        # what looks the same from both ends of the file.
        transactions.iloc[::-1],
        transactions.sample(frac=1, random_state=1),
    ]
    for shuffled in orders:
        features = _build(builder, shuffled).loc[transactions.index]
        assert_same_values(features, expected, "the original ones after reordering the rows")


CHECKS: dict[str, Check] = {
    "output": check_output,
    "input unchanged": check_input_unchanged,
    "future": check_future,
    "same time": check_same_time,
    "other cards": check_other_cards,
    "labels": check_labels,
    "row order": check_row_order,
}


def check_no_leakage(builder: Builder, transactions: pd.DataFrame | None = None) -> None:
    """Run every check. Wrong limits of a window are only seen by check_history."""
    if transactions is None:
        transactions = sample_transactions()
    for check in CHECKS.values():
        check(builder, transactions)


def check_history(
    builder: Builder,
    window: pd.Timedelta,
    columns: Mapping[str, str],
    transactions: pd.DataFrame | None = None,
) -> None:
    """Compare features with the reference. `columns` maps each feature to a reference column."""
    if transactions is None:
        transactions = sample_transactions(window)
    _require_valid(transactions)
    moments = set(zip(transactions[CARD_ID], transactions[TRANSACTION_TIME], strict=True))
    _require(
        any((card, time - window) in moments for card, time in moments),
        "no event is exactly on the edge of the window",
    )
    features = _build_all(builder, transactions)
    reference = card_history(transactions, window)
    if (
        not columns
        or not set(columns) <= set(features)
        or not set(columns.values()) <= set(reference)
    ):
        raise ValueError(f"The columns must map {list(features)} to {list(reference)}")
    expected = pd.DataFrame({name: reference[source] for name, source in columns.items()})
    assert_same_values(features[list(columns)], expected, "the reference")
