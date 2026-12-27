import math
from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest
from leakage import card_history, check_history, check_no_leakage, sample_transactions

from fraud_platform.features.behaviour import build_behaviour_features
from fraud_platform.features.schema import (
    AMOUNT,
    CARD_ID,
    IS_FRAUD,
    TRANSACTION_ID,
    TRANSACTION_TIME,
)
from fraud_platform.ingestion import split

# Dividing by an empty window gives the right missing value, but also a warning on every call.
pytestmark = pytest.mark.filterwarnings("error")

WINDOWS = {
    "1h": pd.Timedelta(hours=1),
    "1d": pd.Timedelta(days=1),
    "7d": pd.Timedelta(days=7),
    "30d": pd.Timedelta(days=30),
}
SECONDS = "card_seconds_since_last"
FEATURES = [
    *(
        f"card_{name}_{label}"
        for label in WINDOWS
        for name in ("count", "amount_sum", "amount_mean")
    ),
    SECONDS,
]
REQUIRED = [TRANSACTION_ID, TRANSACTION_TIME, CARD_ID, AMOUNT]


def names(label: str) -> dict[str, str]:
    return {
        f"card_count_{label}": "count",
        f"card_amount_sum_{label}": "sum",
        f"card_amount_mean_{label}": "mean",
        SECONDS: "seconds_since_last",
    }


def transactions(events: list[tuple[int, str, float]]) -> pd.DataFrame:
    """Only the columns that the builder needs, one row per card, time and amount."""
    cards, times, amounts = zip(*events, strict=True)
    return pd.DataFrame(
        {
            TRANSACTION_ID: [f"{number:032x}" for number in range(len(events))],
            TRANSACTION_TIME: pd.to_datetime(list(times), format="ISO8601").astype(
                "datetime64[us]"
            ),
            CARD_ID: list(cards),
            AMOUNT: list(amounts),
        }
    )


def random_transactions(rows: int, seed: int) -> pd.DataFrame:
    """Few distinct times, half an hour apart, so ties and events on every edge are common."""
    random = np.random.default_rng(seed)
    steps = random.integers(0, 2 * 24 * 45, rows)
    return pd.DataFrame(
        {
            TRANSACTION_ID: [f"{number:032x}" for number in range(rows)],
            TRANSACTION_TIME: pd.Timestamp("2019-01-01") + pd.to_timedelta(steps * 30, unit="min"),
            CARD_ID: random.choice([9, 2, 5], rows, p=[0.8, 0.15, 0.05]),
            AMOUNT: random.lognormal(3, 2, rows).round(2),
        }
    )


@pytest.mark.parametrize("window", WINDOWS.values(), ids=list(WINDOWS))
def test_features_do_not_leak(window: pd.Timedelta) -> None:
    check_no_leakage(build_behaviour_features, sample_transactions(window))


@pytest.mark.parametrize("label", WINDOWS)
def test_each_window_matches_the_reference(label: str) -> None:
    check_history(build_behaviour_features, WINDOWS[label], names(label))


@pytest.mark.parametrize("seed", range(3))
def test_random_histories_match_the_reference(seed: int) -> None:
    sample = random_transactions(400, seed)
    features = build_behaviour_features(sample)
    for label, window in WINDOWS.items():
        reference = card_history(sample, window)
        assert reference["count"].max() > 1
        for name, source in names(label).items():
            pd.testing.assert_series_equal(
                features[name],
                reference[source],
                check_names=False,
                check_dtype=False,
                rtol=1e-9,
                atol=0,
            )


def test_hand_computed_history() -> None:
    sample = transactions(
        [
            (1, "2019-03-01 12:00:00", 10.0),
            (1, "2019-03-24 12:00:00", 20.0),
            (1, "2019-03-30 13:00:00", 40.0),
            (2, "2019-03-31 11:59:59", 500.0),
            (1, "2019-03-31 11:00:00", 80.0),
            (1, "2019-03-31 12:00:00", 160.0),
            (1, "2019-03-31 12:00:00", 320.0),
            (1, "2019-06-01 12:00:00", 640.0),
        ]
    )
    features = build_behaviour_features(sample)
    assert list(features.columns) == FEATURES
    nan = math.nan
    # Count, sum and mean for 1 hour, 1 day, 7 days and 30 days, then seconds since the last one.
    none = [0, 0, nan]
    tied = [1, 80, 80, 2, 120, 60, 3, 140, 140 / 3, 4, 150, 37.5, 3600]
    expected = [
        [*none * 4, nan],
        [*none * 3, 1, 10, 10, 23 * 86400],
        [*none * 2, 1, 20, 20, 2, 30, 15, 6 * 86400 + 3600],
        [*none * 4, nan],
        [*none, 1, 40, 40, 2, 60, 30, 3, 70, 70 / 3, 22 * 3600],
        tied,
        tied,
        [*none * 4, 62 * 86400],
    ]
    np.testing.assert_allclose(features.to_numpy(dtype=float), expected, rtol=1e-12, atol=0)


@pytest.mark.parametrize("label", WINDOWS)
def test_window_includes_its_lower_edge_and_nothing_before(label: str) -> None:
    now = pd.Timestamp("2019-06-01")
    edge = now - WINDOWS[label]
    step = pd.Timedelta(microseconds=1)
    sample = transactions(
        [
            (1, str(edge - step), 1.0),
            (1, str(edge), 2.0),
            (1, str(now - step), 4.0),
            (1, str(now), 8.0),
        ]
    )
    last = build_behaviour_features(sample).iloc[-1]
    assert last[f"card_count_{label}"] == 2
    assert last[f"card_amount_sum_{label}"] == 6.0


def test_nanosecond_times_are_not_rounded_into_ties() -> None:
    sample = transactions([(1, "2019-06-01", 1.0), (1, "2019-06-01", 2.0)])
    times = pd.Series(np.datetime64("2019-06-01", "ns") + np.arange(2))
    features = build_behaviour_features(sample.assign(**{TRANSACTION_TIME: times}))
    assert features["card_count_1h"].tolist() == [0, 1]


def test_large_history_does_not_disturb_a_small_window() -> None:
    random = np.random.default_rng(3)
    start = pd.Timestamp("2019-01-01")
    large = [
        (1, str(start + pd.Timedelta(minutes=number)), float(amount))
        for number, amount in enumerate(random.uniform(1e11, 1e12, 5000))
    ]
    small = [
        (1, str(start + pd.Timedelta(days=60, minutes=number)), amount)
        for number, amount in enumerate([0.01, 0.07, 0.03, 0.1])
    ]
    later = [(1, str(start + pd.Timedelta(days=120)), 5.0)]
    features = build_behaviour_features(transactions([*large, *small, *later]))
    sums = features["card_amount_sum_30d"].tolist()[-5:]
    assert sums[0] == 0
    assert sums[1:4] == pytest.approx([0.01, 0.08, 0.11], rel=1e-12, abs=0)
    assert sums[4] == 0


def test_any_row_order_gives_identical_values() -> None:
    sample = random_transactions(400, seed=4)
    expected = build_behaviour_features(sample)
    for seed in range(3):
        shuffled = build_behaviour_features(sample.sample(frac=1, random_state=seed))
        pd.testing.assert_frame_equal(shuffled.loc[sample.index], expected, check_exact=True)


def test_amount_precision_does_not_change_the_result() -> None:
    sample = random_transactions(400, seed=5)
    single = sample.astype({AMOUNT: "float32"})
    double = single.astype({AMOUNT: "float64"})
    pd.testing.assert_frame_equal(
        build_behaviour_features(single), build_behaviour_features(double), check_exact=True
    )


def test_label_and_other_columns_are_not_needed() -> None:
    sample = sample_transactions()
    assert set(sample.columns) == set(split.COLUMNS)
    expected = build_behaviour_features(sample)
    pd.testing.assert_frame_equal(build_behaviour_features(sample[REQUIRED]), expected)
    assert not {CARD_ID, IS_FRAUD} & set(expected.columns)


def test_card_numbers_do_not_change_the_result() -> None:
    sample = random_transactions(200, seed=6)
    renamed = sample.assign(**{CARD_ID: sample[CARD_ID].map({9: "a", 2: "z", 5: "m"})})
    pd.testing.assert_frame_equal(
        build_behaviour_features(renamed), build_behaviour_features(sample), check_exact=True
    )


def test_joined_splits_keep_their_repeated_index_and_share_history() -> None:
    first = transactions([(1, "2019-06-01 10:00", 1.0), (2, "2019-06-01 10:00", 2.0)])
    second = transactions([(2, "2019-06-01 10:30", 4.0), (1, "2019-06-01 10:30", 8.0)])
    second[TRANSACTION_ID] = ["a", "b"]
    features = build_behaviour_features(pd.concat([first, second]))
    assert features.index.tolist() == [0, 1, 0, 1]
    assert features["card_amount_sum_1h"].tolist() == [0, 0, 2, 1]


def test_no_transactions_give_no_rows_and_the_same_columns() -> None:
    sample = sample_transactions()
    features = build_behaviour_features(sample.iloc[:0])
    assert len(features) == 0
    pd.testing.assert_series_equal(features.dtypes, build_behaviour_features(sample).dtypes)


def with_value(name: str, value: object) -> Callable[[pd.DataFrame], pd.DataFrame]:
    def change(sample: pd.DataFrame) -> pd.DataFrame:
        values = sample[name].tolist()
        values[4] = value
        return sample.assign(**{name: pd.Series(values, index=sample.index)})

    return change


@pytest.mark.parametrize(
    ("change", "message"),
    [
        *(
            (lambda sample, name=name: sample.drop(columns=name), f"Missing columns: {name}$")
            for name in REQUIRED
        ),
        (lambda sample: pd.concat([sample, sample[[AMOUNT]]], axis=1), "repeated names"),
        (with_value(TRANSACTION_ID, None), f"{TRANSACTION_ID} has missing values"),
        (with_value(TRANSACTION_TIME, pd.NaT), f"{TRANSACTION_TIME} has missing values"),
        (with_value(CARD_ID, None), f"{CARD_ID} has missing values"),
        (with_value(AMOUNT, math.nan), f"{AMOUNT} has missing values"),
        (
            lambda s: s.astype({AMOUNT: "Float64"}).replace({AMOUNT: {16.0: pd.NA}}),
            "missing values",
        ),
        (with_value(AMOUNT, math.inf), "positive and finite"),
        (with_value(AMOUNT, -math.inf), "positive and finite"),
        (with_value(AMOUNT, 0.0), "positive and finite"),
        (with_value(AMOUNT, -987.25), "positive and finite"),
        (lambda sample: sample.astype({AMOUNT: "str"}), f"{AMOUNT} must be a number"),
        (lambda sample: sample.astype({AMOUNT: "bool"}), f"{AMOUNT} must be a number"),
        (lambda sample: sample.astype({TRANSACTION_TIME: "str"}), "without a time zone"),
        (
            lambda s: s.assign(**{TRANSACTION_TIME: s[TRANSACTION_TIME].dt.tz_localize("UTC")}),
            "without a time zone",
        ),
        (with_value(TRANSACTION_ID, f"{0:032x}"), f"{TRANSACTION_ID} has repeated values"),
    ],
)
def test_bad_input_is_refused(change: Callable[[pd.DataFrame], pd.DataFrame], message: str) -> None:
    with pytest.raises(ValueError, match=message) as error:
        build_behaviour_features(change(sample_transactions()))
    # Column names may hold no digits, so any digit would come from the data.
    assert not any(character.isdigit() for character in str(error.value))
    assert error.value.__cause__ is None
