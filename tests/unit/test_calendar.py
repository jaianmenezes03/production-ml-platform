from collections.abc import Callable
from typing import Literal

import pandas as pd
import pytest
from leakage import CARD_ID, check_no_leakage, sample_transactions

from fraud_platform.features.calendar import build_calendar
from fraud_platform.features.schema import IS_FRAUD, TRANSACTION_TIME

HOUR = "hour_of_day"


def at(*times: str) -> pd.DataFrame:
    return pd.DataFrame({TRANSACTION_TIME: pd.Series(times, dtype="datetime64[us]")})


def test_builder_does_not_leak() -> None:
    check_no_leakage(build_calendar)


@pytest.mark.parametrize("dtype", ["datetime64[s]", "datetime64[us]", "datetime64[ns]"])
def test_known_hours(
    dtype: Literal["datetime64[s]", "datetime64[us]", "datetime64[ns]"],
) -> None:
    transactions = at(
        "2019-01-01 00:00:00",
        "2019-01-01 00:59:59",
        "2019-01-01 01:00:00",
        "2020-02-29 12:30:00",
        "2020-06-21 13:00:00",
        "2020-12-31 23:00:00",
        "2020-12-31 23:59:59",
        "2021-01-01 00:00:00",
    ).astype(dtype)
    assert build_calendar(transactions)[HOUR].tolist() == [0, 0, 1, 12, 13, 23, 23, 0]


def test_the_last_instant_of_the_day_is_not_rounded_up() -> None:
    assert build_calendar(at("2019-01-01 23:59:59.999999"))[HOUR].tolist() == [23]


def test_only_the_hour_is_returned_and_only_the_time_is_needed() -> None:
    transactions = sample_transactions()
    features = build_calendar(transactions)
    assert list(features) == [HOUR]
    assert features[HOUR].dtype == "int32"
    unlabelled = transactions.drop(columns=[IS_FRAUD, CARD_ID])
    pd.testing.assert_frame_equal(build_calendar(unlabelled), features)
    pd.testing.assert_frame_equal(build_calendar(transactions[[TRANSACTION_TIME]]), features)


def test_repeated_index_labels_are_kept() -> None:
    # Each split starts from zero, so joining two of them repeats every label.
    joined = pd.concat([at("2019-01-01 05:00:00"), at("2019-01-01 17:00:00")])
    features = build_calendar(joined)
    assert features.index.tolist() == [0, 0]
    assert features[HOUR].tolist() == [5, 17]


def test_no_transactions_give_no_features() -> None:
    features = build_calendar(sample_transactions().iloc[:0])
    assert features.shape == (0, 1)
    assert features[HOUR].dtype == "int32"


def test_a_missing_time_is_refused() -> None:
    broken = at("2019-01-01 05:00:00", "NaT", "2019-01-01 17:00:00")
    with pytest.raises(ValueError, match=f"^{TRANSACTION_TIME} must not have missing times$"):
        build_calendar(broken)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda frame: frame.drop(columns=TRANSACTION_TIME), "must be exactly one column$"),
        (lambda frame: pd.concat([frame, frame], axis=1), "must be exactly one column$"),
        (lambda frame: frame.astype("str"), "must be a datetime column without a timezone$"),
        (lambda frame: frame.astype("object"), "must be a datetime column without a timezone$"),
        (lambda frame: frame.astype("int64"), "must be a datetime column without a timezone$"),
        (
            # The same instant has another hour in each timezone, and the dataset names none.
            lambda frame: frame.apply(lambda times: times.dt.tz_localize("UTC")),
            "must be a datetime column without a timezone$",
        ),
    ],
    ids=["missing", "repeated", "text", "objects", "numbers", "timezone"],
)
def test_wrong_columns_are_refused(
    change: Callable[[pd.DataFrame], pd.DataFrame], problem: str
) -> None:
    with pytest.raises(ValueError, match=f"^{TRANSACTION_TIME} {problem}"):
        build_calendar(change(at("2019-01-01 05:00:00", "2019-01-01 17:00:00")))
