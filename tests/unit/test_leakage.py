from collections.abc import Callable
from typing import Literal, NamedTuple

import leakage
import pandas as pd
import pandera.pandas as pa
import pytest
from leakage import (
    CARD_ID,
    CHECKS,
    COLUMNS,
    Builder,
    Check,
    assert_same_values,
    card_history,
    check_history,
    check_labels,
    check_no_leakage,
    check_other_cards,
    check_row_order,
    check_same_time,
    sample_transactions,
)

from fraud_platform.features.schema import (
    AMOUNT,
    IS_FRAUD,
    MERCHANT,
    RAW_SCHEMA,
    TRANSACTION_ID,
    TRANSACTION_TIME,
)

WINDOW = pd.Timedelta(days=1)
HISTORY = {"count": "count", "sum": "sum", "mean": "mean", "seconds": "seconds_since_last"}
ALL_CHECKS = set(CHECKS)


def correct(transactions: pd.DataFrame) -> pd.DataFrame:
    """Vectorised on purpose, so that agreeing with the loops of the reference means something."""
    keys = [CARD_ID, TRANSACTION_TIME]
    # One row per card and moment. Tied events then cannot see each other.
    moments = transactions.groupby(keys)[AMOUNT].agg(["size", "sum"]).reset_index()
    past = (
        moments.set_index(TRANSACTION_TIME)
        .groupby(CARD_ID)[["size", "sum"]]
        .rolling(WINDOW, closed="left")
        .sum()
        .fillna(0)
        .reset_index(drop=True)
    )
    elapsed = moments[TRANSACTION_TIME] - moments.groupby(CARD_ID)[TRANSACTION_TIME].shift()
    history = moments[keys].assign(
        count=past["size"],
        sum=past["sum"],
        mean=past["sum"] / past["size"],
        seconds=elapsed.dt.total_seconds(),
    )
    features = transactions[keys].merge(history, how="left", on=keys).drop(columns=keys)
    features.index = transactions.index
    return features.assign(amount=transactions[AMOUNT], hour=transactions[TRANSACTION_TIME].dt.hour)


class Event(NamedTuple):
    id: str
    time: pd.Timestamp
    card: int
    merchant: str
    amount: float
    is_fraud: int


EVENT_COLUMNS = [TRANSACTION_ID, TRANSACTION_TIME, CARD_ID, MERCHANT, AMOUNT, IS_FRAUD]


def per_row(rule: Callable[[list[Event], Event], float]) -> Builder:
    """Build one feature from a rule that receives all the events and the current one."""

    def build(transactions: pd.DataFrame) -> pd.DataFrame:
        columns = (transactions[name] for name in EVENT_COLUMNS)
        events = [Event(*values) for values in zip(*columns, strict=True)]
        values = [rule(events, event) for event in events]
        return pd.DataFrame({"feature": values}, index=transactions.index)

    return build


def past_of_card(events: list[Event], now: Event) -> list[Event]:
    return [event for event in events if event.card == now.card and event.time < now.time]


def future_amount(events: list[Event], now: Event) -> float:
    return sum(event.amount for event in events if event.card == now.card and event.time > now.time)


def tied_amounts(events: list[Event], now: Event) -> list[float]:
    return [
        event.amount
        for event in events
        if event.card == now.card and event.time == now.time and event.id != now.id
    ]


def tie_count(events: list[Event], now: Event) -> float:
    return len(tied_amounts(events, now))


def large_tie(events: list[Event], now: Event) -> float:
    # No tie of the sample is this large, so removing the ties alone would not reveal it.
    return now.amount + any(amount > 1024 for amount in tied_amounts(events, now))


def past_frauds(events: list[Event], now: Event) -> float:
    return sum(event.is_fraud for event in past_of_card(events, now))


def past_events_with_same_label(events: list[Event], now: Event) -> float:
    # Flipping every label at once does not change this one.
    return sum(event.is_fraud == now.is_fraud for event in past_of_card(events, now))


def has_past_good_purchase(events: list[Event], now: Event) -> float:
    # Every history of the sample starts with one, so clearing the labels does not change it.
    return any(not event.is_fraud for event in past_of_card(events, now))


def starts_with(*labels: int) -> Builder:
    """See whether the first past events of the card have these labels."""

    def rule(events: list[Event], now: Event) -> float:
        past = sorted(past_of_card(events, now), key=lambda event: (event.time, event.id))
        return now.amount + ([event.is_fraud for event in past[: len(labels)]] == list(labels))

    return per_row(rule)


def label_on_a_large_value(transactions: pd.DataFrame) -> pd.DataFrame:
    # Relative to the value, the label is smaller than the tolerance of the other checks.
    large = 1e9 + transactions[AMOUNT] + 0.25 * transactions[IS_FRAUD].astype(float)
    return large.to_frame("feature")


def merchant_history(events: list[Event], now: Event) -> float:
    return sum(event.merchant == now.merchant and event.time < now.time for event in events)


def last_listed_amount(events: list[Event], now: Event) -> float:
    past = past_of_card(events, now)
    return past[-1].amount if past else float("nan")


def previous_amount_with_ties_by_position(events: list[Event], now: Event) -> float:
    past = past_of_card(events, now)
    return max(past, key=lambda event: event.time).amount if past else float("nan")


def first_and_last_listed_amount(events: list[Event], now: Event) -> float:
    # Reversing the file does not change this one.
    past = past_of_card(events, now)
    return past[0].amount + past[-1].amount if past else float("nan")


def amounts_in_window(events: list[Event], now: Event) -> list[float]:
    start = now.time - WINDOW
    return [event.amount for event in past_of_card(events, now) if event.time >= start]


def mean_in_window(events: list[Event], now: Event) -> float:
    amounts = amounts_in_window(events, now)
    return sum(amounts) / len(amounts) if amounts else float("nan")


def count_with_own_row(events: list[Event], now: Event) -> float:
    return len(amounts_in_window(events, now)) + 1


def count_without_the_edge(events: list[Event], now: Event) -> float:
    return sum(event.time > now.time - WINDOW for event in past_of_card(events, now))


def whole_card_average(transactions: pd.DataFrame) -> pd.DataFrame:
    return transactions.groupby(CARD_ID)[[AMOUNT]].transform("mean")


def listed_position(transactions: pd.DataFrame) -> pd.DataFrame:
    return transactions.groupby(CARD_ID).cumcount().to_frame("position")


def rolling(closed: Literal["both", "right", "neither"]) -> Builder:
    def build(transactions: pd.DataFrame) -> pd.DataFrame:
        ordered = transactions.sort_values([CARD_ID, TRANSACTION_TIME, TRANSACTION_ID])
        amounts = ordered.set_index(TRANSACTION_TIME).groupby(CARD_ID)[AMOUNT]
        counts = amounts.rolling(WINDOW, closed=closed).count().fillna(0).to_numpy()
        return pd.DataFrame({"count": counts}, index=ordered.index).loc[transactions.index]

    return build


def overwrites_input(transactions: pd.DataFrame) -> pd.DataFrame:
    features = transactions[[AMOUNT]] * 2
    transactions.loc[:, AMOUNT] = 0.0
    return features


def adds_column(transactions: pd.DataFrame) -> pd.DataFrame:
    features = transactions[[AMOUNT]] * 2
    transactions["double"] = features[AMOUNT]
    return features


def drops_first_purchases(transactions: pd.DataFrame) -> pd.DataFrame:
    return correct(transactions).dropna()


# Every wrong builder, with exactly the checks that must reject it.
WRONG_BUILDERS: dict[str, tuple[Builder, set[str]]] = {
    "future rows": (per_row(future_amount), {"future"}),
    "same timestamp": (per_row(tie_count), {"same time"}),
    "large tie": (per_row(large_tie), {"same time"}),
    "whole-card average": (whole_card_average, {"future", "same time"}),
    "own label": (lambda frame: frame[[IS_FRAUD]], {"labels"}),
    "past labels": (per_row(past_frauds), {"labels"}),
    "label agreement": (per_row(past_events_with_same_label), {"labels"}),
    "past good purchase": (per_row(has_past_good_purchase), {"labels"}),
    "two frauds at the start": (starts_with(1, 1), {"labels"}),
    # One card starts with 0, 1, 0, 1. Each of these appears after a single kind of change.
    "labels after flipping": (starts_with(1, 0, 1, 0), {"labels"}),
    "labels after clearing": (starts_with(0, 0, 0, 0), {"labels"}),
    "labels after setting": (starts_with(1, 1, 1, 1), {"labels"}),
    "labels after flipping one": (starts_with(1, 1, 0, 1), {"labels"}),
    "label on a large value": (label_on_a_large_value, {"labels"}),
    "other cards": (per_row(merchant_history), {"other cards"}),
    "row order among past events": (per_row(last_listed_amount), {"row order"}),
    "ties broken by position": (per_row(previous_amount_with_ties_by_position), {"row order"}),
    "both ends of the file": (per_row(first_and_last_listed_amount), {"row order"}),
    "position in the file": (listed_position, {"future", "same time", "row order"}),
    "window closed at t": (rolling("both"), {"same time"}),
    "overwrites the input": (overwrites_input, {"input unchanged"}),
    "adds a column to the input": (adds_column, {"input unchanged"}),
    "drops rows": (drops_first_purchases, ALL_CHECKS),
    "resets the index": (lambda frame: correct(frame).reset_index(drop=True), ALL_CHECKS),
    "returns rows sorted": (lambda frame: correct(frame).sort_index(), ALL_CHECKS),
    "no columns": (lambda frame: frame[[]], ALL_CHECKS),
    "repeated columns": (lambda frame: pd.concat([correct(frame)] * 2, axis=1), ALL_CHECKS),
    "only missing values": (lambda frame: correct(frame) * float("nan"), ALL_CHECKS),
    "one missing column": (lambda frame: correct(frame).assign(x=float("nan")), ALL_CHECKS),
    "constant column": (lambda frame: correct(frame).assign(x=0), ALL_CHECKS),
}


def test_correct_builder_passes_every_check() -> None:
    check_no_leakage(correct)
    check_history(correct, WINDOW, HISTORY)


@pytest.mark.parametrize("name", WRONG_BUILDERS)
def test_wrong_builder_is_rejected_by_the_expected_checks(name: str) -> None:
    builder, expected = WRONG_BUILDERS[name]
    rejected_by = set()
    for check_name, check in CHECKS.items():
        try:
            check(builder, sample_transactions())
        except AssertionError:
            rejected_by.add(check_name)
    assert rejected_by == expected


def test_running_everything_calls_each_check(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[tuple[str, Builder]] = []

    def recorder(name: str) -> Check:
        return lambda builder, transactions: called.append((name, builder))

    for name in CHECKS:
        monkeypatch.setitem(CHECKS, name, recorder(name))
    check_no_leakage(correct)
    assert called == [(name, correct) for name in CHECKS]


def test_the_list_holds_every_check_of_a_builder_alone() -> None:
    # check_history also needs a window, and check_no_leakage runs the list.
    names = {name for name in vars(leakage) if name.startswith("check_")}
    assert {check.__name__ for check in CHECKS.values()} == names - {
        "check_history",
        "check_no_leakage",
    }


@pytest.mark.parametrize("closed", ["both", "right", "neither"])
def test_window_with_wrong_limits_is_rejected(
    closed: Literal["both", "right", "neither"],
) -> None:
    with pytest.raises(AssertionError, match="reference"):
        check_history(rolling(closed), WINDOW, {"count": "count"})


@pytest.mark.parametrize("column", ["mean", "seconds"])
def test_zero_instead_of_missing_history_is_rejected(column: str) -> None:
    def fills_with_zero(transactions: pd.DataFrame) -> pd.DataFrame:
        return correct(transactions).fillna({column: 0})

    with pytest.raises(AssertionError, match="reference"):
        check_history(fills_with_zero, WINDOW, HISTORY)


def test_window_that_misses_its_exact_edge_is_rejected() -> None:
    builder = per_row(count_without_the_edge)
    check_no_leakage(builder)
    with pytest.raises(AssertionError, match="reference"):
        check_history(builder, WINDOW, {"feature": "count"})


def test_window_that_counts_its_own_row_is_rejected() -> None:
    # The row may use its own amount, so only the reference can tell that the window is wrong.
    builder = per_row(count_with_own_row)
    check_no_leakage(builder)
    with pytest.raises(AssertionError, match="reference"):
        check_history(builder, WINDOW, {"feature": "count"})


def test_reference_matches_hand_computed_values() -> None:
    start = pd.Timestamp("2019-01-01")
    hours = [24, 0, 24, 23, 25, 72, 24]
    transactions = pd.DataFrame(
        {
            CARD_ID: [1, 1, 1, 1, 1, 1, 2],
            TRANSACTION_TIME: [start + pd.Timedelta(hours=hour) for hour in hours],
            AMOUNT: [4.0, 1.0, 8.0, 2.0, 16.0, 32.0, 64.0],
        },
        index=[5, 3, 9, 1, 7, 2, 8],
    )
    nan = float("nan")
    expected = pd.DataFrame(
        {
            "count": [2, 0, 2, 1, 3, 0, 0],
            "sum": [3.0, 0.0, 3.0, 1.0, 14.0, 0.0, 0.0],
            "mean": [1.5, nan, 1.5, 1.0, 14 / 3, nan, nan],
            "seconds_since_last": [3600, nan, 3600, 23 * 3600, 3600, 47 * 3600, nan],
        },
        index=transactions.index,
    )
    assert_same_values(card_history(transactions, WINDOW), expected, "hand-computed values")


@pytest.mark.parametrize("window", [pd.Timedelta(0), pd.Timedelta(days=-1)])
def test_reference_refuses_an_empty_window(window: pd.Timedelta) -> None:
    with pytest.raises(ValueError, match="window"):
        card_history(sample_transactions(), window)


@pytest.mark.parametrize("hours", [1, 24, 24 * 30])
def test_sample_holds_the_hard_cases(hours: int) -> None:
    window = pd.Timedelta(hours=hours)
    sample = sample_transactions(window)
    times = sample[TRANSACTION_TIME]
    assert set(sample.columns) == set(COLUMNS)
    assert not times.is_monotonic_increasing
    assert not sample.index.is_monotonic_increasing
    pa.DataFrameSchema(
        {name: RAW_SCHEMA.columns[name] for name in COLUMNS if name != CARD_ID}
    ).validate(sample)
    history = card_history(sample, window)
    has_past = history["seconds_since_last"].notna()
    assert (has_past & (history["count"] == 0)).any()
    assert (~has_past).sum() > sample[CARD_ID].nunique()
    # Each subset of the amounts has its own sum, so a wrong set of events never looks right.
    assert (sample[AMOUNT].map(float.hex).str.startswith("0x1.0000")).all()
    assert sample[AMOUNT].is_unique


def test_checks_refuse_transactions_that_would_hide_a_leak() -> None:
    sample = sample_transactions()
    one_card = sample[sample[CARD_ID] == sample[CARD_ID].iloc[0]]
    without_ties = sample.drop_duplicates(TRANSACTION_TIME)
    for check, transactions in (
        (check_other_cards, one_card),
        (check_same_time, without_ties),
        (check_row_order, sample.head(1)),
        (check_labels, sample.head(0)),
    ):
        with pytest.raises(ValueError, match="cannot be used"):
            check(correct, transactions)
    with pytest.raises(ValueError, match="edge"):
        check_history(correct, WINDOW, HISTORY, sample_transactions(WINDOW * 5))


@pytest.mark.parametrize("name", CHECKS)
def test_checks_refuse_malformed_transactions(name: str) -> None:
    sample = sample_transactions()
    malformed = {
        "missing time": sample.assign(
            **{TRANSACTION_TIME: sample[TRANSACTION_TIME].where(sample[AMOUNT] > 1)}
        ),
        "infinite amount": sample.assign(**{AMOUNT: float("inf")}),
        "extra column": sample.assign(unix_time=1),
        "absent column": sample.drop(columns=IS_FRAUD),
        "repeated index": sample.set_axis([0] * len(sample)),
        "repeated id": sample.assign(**{TRANSACTION_ID: "a" * 32}),
        "unknown label": sample.assign(**{IS_FRAUD: 2}),
    }
    for transactions in malformed.values():
        with pytest.raises(ValueError, match="cannot be used"):
            CHECKS[name](correct, transactions)


def test_history_columns_must_be_named_correctly() -> None:
    for columns in ({}, {"count": "total"}, {"absent": "count"}):
        with pytest.raises(ValueError, match="columns"):
            check_history(correct, WINDOW, columns)


def test_tolerance_follows_the_precision_of_the_feature() -> None:
    def scaled(factor: float, dtype: Literal["float32", "float64"]) -> Builder:
        return lambda frame: (per_row(mean_in_window)(frame) * factor).astype(dtype)

    check_no_leakage(scaled(1, "float32"))
    check_history(scaled(1, "float32"), WINDOW, {"feature": "mean"})
    for builder in (scaled(1 + 1e-5, "float32"), scaled(1 + 1e-7, "float64")):
        with pytest.raises(AssertionError, match="reference"):
            check_history(builder, WINDOW, {"feature": "mean"})


def test_a_small_difference_next_to_a_large_number_is_seen() -> None:
    expected = pd.DataFrame({"feature": [1e9, 0.0, 1.0]})
    for actual in ([1e9, 1e-9, 1.0], [1e9, 0.0, 1.001], [1e9, float("nan"), 1.0]):
        with pytest.raises(AssertionError):
            assert_same_values(pd.DataFrame({"feature": actual}), expected, "values")
