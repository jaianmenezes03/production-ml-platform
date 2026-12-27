"""Column names and rules of the raw Sparkov transactions."""

import math
from collections.abc import Callable
from typing import Any

import pandas as pd
import pandera.pandas as pa

TRANSACTION_TIME = "trans_date_trans_time"
CARD_NUMBER = "cc_num"
MERCHANT = "merchant"
CATEGORY = "category"
AMOUNT = "amt"
FIRST_NAME = "first"
LAST_NAME = "last"
GENDER = "gender"
STREET = "street"
CITY = "city"
STATE = "state"
ZIP_CODE = "zip"
LATITUDE = "lat"
LONGITUDE = "long"
CITY_POPULATION = "city_pop"
JOB = "job"
BIRTH_DATE = "dob"
TRANSACTION_ID = "trans_num"
UNIX_TIME = "unix_time"
MERCHANT_LATITUDE = "merch_lat"
MERCHANT_LONGITUDE = "merch_long"
IS_FRAUD = "is_fraud"
# Written by the split in place of the card number. Groups the history of a card and must never be a
# feature.
CARD_ID = "card_id"

CATEGORIES = (
    "entertainment",
    "food_dining",
    "gas_transport",
    "grocery_net",
    "grocery_pos",
    "health_fitness",
    "home",
    "kids_pets",
    "misc_net",
    "misc_pos",
    "personal_care",
    "shopping_net",
    "shopping_pos",
    "travel",
)
# The 50 states and the District of Columbia.
STATES = (
    "AK",
    "AL",
    "AR",
    "AZ",
    "CA",
    "CO",
    "CT",
    "DC",
    "DE",
    "FL",
    "GA",
    "HI",
    "IA",
    "ID",
    "IL",
    "IN",
    "KS",
    "KY",
    "LA",
    "MA",
    "MD",
    "ME",
    "MI",
    "MN",
    "MO",
    "MS",
    "MT",
    "NC",
    "ND",
    "NE",
    "NH",
    "NJ",
    "NM",
    "NV",
    "NY",
    "OH",
    "OK",
    "OR",
    "PA",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VA",
    "VT",
    "WA",
    "WI",
    "WV",
    "WY",
)

# The generator places each merchant within one degree of the customer on both axes. Subtracting
# two coordinates exactly one degree apart can give slightly more than one, so rounding is
# tolerated. The margin is far below the sixth decimal, the last one in the files.
MAX_MERCHANT_OFFSET_DEGREES = 1.0 + 1e-9
# The transaction clock is unix_time moved forward by seven calendar years. 29 February 2012 becomes
# 28 February 2019, and 29 February 2020 never occurs. Moving back instead would lose that day.
CLOCK_OFFSET = pd.DateOffset(years=7)


def _rule(is_valid: Callable[[Any], "pd.Series[bool]"], error: str) -> pa.Check:
    # Keep a single failing row. A rule broken everywhere would otherwise copy the whole dataset
    # into the error, and the number of broken rows is available without it.
    return pa.Check(is_valid, error=error, n_failure_cases=1)


def _matches(pattern: str, error: str) -> pa.Check:
    return _rule(lambda values: values.str.fullmatch(pattern), error)


def _one_of(allowed: tuple[str | int, ...], error: str) -> pa.Check:
    return _rule(lambda values: values.isin(allowed), error)


def _text() -> pa.Column:
    return pa.Column("str", _matches(r"(?s).*\S.*", "must not be blank"))


def _coordinate(limit: int) -> pa.Column:
    return pa.Column(
        "float64", _rule(lambda values: values.abs() <= limit, f"must be within {limit} degrees")
    )


# Rules across columns accept missing values, which each column already reports.
def _clocks_agree(frame: pd.DataFrame) -> "pd.Series[bool]":
    # A number too large to be a date becomes missing here, and still counts as a broken row.
    unix_clock = pd.to_datetime(frame[UNIX_TIME], unit="s", errors="coerce")
    expected = unix_clock.astype("datetime64[us]") + CLOCK_OFFSET
    is_missing = frame[[TRANSACTION_TIME, UNIX_TIME]].isna().any(axis="columns")
    return is_missing | (frame[TRANSACTION_TIME] == expected)


def _merchant_is_near(frame: pd.DataFrame) -> "pd.Series[bool]":
    latitude_offset = (frame[LATITUDE] - frame[MERCHANT_LATITUDE]).abs()
    longitude_offset = (frame[LONGITUDE] - frame[MERCHANT_LONGITUDE]).abs()
    return ~(
        (latitude_offset > MAX_MERCHANT_OFFSET_DEGREES)
        | (longitude_offset > MAX_MERCHANT_OFFSET_DEGREES)
    )


def _born_before_transaction(frame: pd.DataFrame) -> "pd.Series[bool]":
    return ~(frame[BIRTH_DATE] >= frame[TRANSACTION_TIME])


RAW_SCHEMA = pa.DataFrameSchema(
    columns={
        TRANSACTION_TIME: pa.Column("datetime64[us]"),
        # A card number has at most 19 digits. Reading it as a number would lose the last ones.
        CARD_NUMBER: pa.Column("str", _matches(r"[0-9]{8,19}", "must have 8 to 19 digits")),
        MERCHANT: _text(),
        CATEGORY: pa.Column("str", _one_of(CATEGORIES, "must be a known category")),
        AMOUNT: pa.Column(
            "float64",
            _rule(lambda values: (values > 0) & (values < math.inf), "must be positive and finite"),
        ),
        FIRST_NAME: _text(),
        LAST_NAME: _text(),
        GENDER: pa.Column("str", _one_of(("F", "M"), "must be F or M")),
        STREET: _text(),
        CITY: _text(),
        STATE: pa.Column("str", _one_of(STATES, "must be a US state")),
        # The source dropped the leading zero of codes in the northeast.
        ZIP_CODE: pa.Column("str", _matches(r"[0-9]{4,5}", "must have 4 or 5 digits")),
        LATITUDE: _coordinate(90),
        LONGITUDE: _coordinate(180),
        CITY_POPULATION: pa.Column("Int64", _rule(lambda values: values > 0, "must be positive")),
        JOB: _text(),
        BIRTH_DATE: pa.Column("datetime64[us]"),
        TRANSACTION_ID: pa.Column(
            "str",
            [
                _matches(r"[0-9a-f]{32}", "must be 32 hexadecimal digits"),
                _rule(lambda values: ~values.duplicated(), "must be unique"),
            ],
        ),
        UNIX_TIME: pa.Column("Int64"),
        MERCHANT_LATITUDE: _coordinate(90),
        MERCHANT_LONGITUDE: _coordinate(180),
        IS_FRAUD: pa.Column("Int64", _one_of((0, 1), "must be 0 or 1")),
    },
    checks=[
        _rule(_clocks_agree, "unix_time must be seven years behind the transaction time"),
        _rule(_merchant_is_near, "merchant must be within one degree of the customer"),
        _rule(_born_before_transaction, "birth date must be before the transaction"),
    ],
    strict=True,
)
