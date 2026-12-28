import json
import math
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
import pytest
from training_data import synthetic_transactions

from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.streaming.events import (
    EventError,
    TransactionEvent,
    decode,
    encode,
    events_of,
)

EVENT = TransactionEvent(
    transaction_id="a" * 32,
    card_id=7,
    time=datetime(2020, 6, 21, 12, 14, 25),
    amount=0.1 + 0.2,
    category="travel",
    latitude=-0.0,
    longitude=-179.99999999999997,
    merchant_latitude=5e-324,
    merchant_longitude=1 / 3,
)
FIELDS = {
    "trans_num": "a" * 32,
    "trans_date_trans_time": "2020-06-21T12:14:25.000000",
    "card_id": 7,
    "amt": 0.30000000000000004,
    "category": "travel",
    "lat": -0.0,
    "long": -179.99999999999997,
    "merch_lat": 5e-324,
    "merch_long": 0.3333333333333333,
}


def test_an_event_has_these_fields_and_no_other() -> None:
    # Written out, so that a label or a new column cannot get in without changing this list.
    assert json.loads(encode(EVENT)) == FIELDS


def test_nothing_is_lost_on_the_way() -> None:
    for event in (EVENT, replace(EVENT, time=datetime(2020, 2, 29, 23, 59, 59, 999999))):
        assert decode(encode(event)) == event
    assert math.copysign(1, decode(encode(EVENT)).latitude) == -1


def test_the_rows_of_a_split_come_back_exactly() -> None:
    transactions = synthetic_transactions()
    decoded = [decode(encode(event)) for event in events_of(transactions)]
    assert [event.transaction_id for event in decoded] == transactions["trans_num"].tolist()
    assert [event.time for event in decoded] == transactions["trans_date_trans_time"].tolist()
    assert [event.card_id for event in decoded] == transactions["card_id"].tolist()
    assert [event.amount for event in decoded] == transactions["amt"].tolist()
    assert [event.category for event in decoded] == transactions["category"].tolist()
    assert [event.latitude for event in decoded] == transactions["lat"].tolist()
    assert [event.longitude for event in decoded] == transactions["long"].tolist()
    assert [event.merchant_latitude for event in decoded] == transactions["merch_lat"].tolist()
    assert [event.merchant_longitude for event in decoded] == transactions["merch_long"].tolist()


def test_an_event_has_what_the_model_needs() -> None:
    transactions = synthetic_transactions()
    pd.testing.assert_frame_equal(
        build_model_inputs(transactions[list(FIELDS)]), build_model_inputs(transactions)
    )


def test_the_label_and_the_merchant_name_never_change_an_event() -> None:
    transactions = synthetic_transactions()
    changed = transactions.assign(is_fraud=1 - transactions["is_fraud"], merchant="other")
    before = [encode(event) for event in events_of(transactions)]
    assert [encode(event) for event in events_of(changed)] == before
    without = transactions.drop(columns=["is_fraud", "merchant"])
    assert [encode(event) for event in events_of(without)] == before


@pytest.mark.parametrize("column", list(FIELDS))
def test_every_field_is_required(column: str) -> None:
    fields = {name: value for name, value in FIELDS.items() if name != column}
    with pytest.raises(EventError, match="fields of an event"):
        decode(json.dumps(fields).encode())
    with pytest.raises(EventError, match=f"no column {column}$"):
        events_of(synthetic_transactions().drop(columns=column))


@pytest.mark.parametrize("extra", ["is_fraud", "merchant", "secret"])
def test_an_extra_field_is_refused(extra: str) -> None:
    with pytest.raises(EventError, match="fields of an event"):
        decode(json.dumps({**FIELDS, extra: 1}).encode())


def test_a_repeated_field_is_refused() -> None:
    text = encode(EVENT).decode()
    with pytest.raises(EventError, match="repeated"):
        decode((text[:-1] + ', "amt": 98765.4}').encode())


WRONG: list[tuple[str, Any]] = [
    ("trans_num", 1),
    ("trans_num", ""),
    ("trans_num", None),
    ("trans_date_trans_time", 1592741665),
    ("trans_date_trans_time", None),
    ("trans_date_trans_time", "2020-06-21"),
    ("trans_date_trans_time", "2020-06-21 12:14:25.000000"),
    ("trans_date_trans_time", "2020-06-21T12:14:25"),
    ("trans_date_trans_time", "2020-06-21T12:14:25.0000009"),
    ("trans_date_trans_time", "2020-06-21T12:14:25.000000+00:00"),
    ("trans_date_trans_time", "2020-06-31T12:14:25.000000"),
    ("card_id", 7.0),
    ("card_id", True),
    ("card_id", "7"),
    ("amt", 98765),
    ("amt", "98765.4"),
    ("amt", True),
    ("amt", 0.0),
    ("amt", -98765.4),
    ("category", "secret"),
    ("category", ["travel"]),
    ("category", None),
    *[(name, value) for name in ("lat", "merch_lat") for value in (90.00001, -90.00001)],
    *[(name, value) for name in ("long", "merch_long") for value in (180.00001, -180.00001)],
    *[
        (name, value)
        for name in ("lat", "long", "merch_lat", "merch_long")
        for value in (1, "1.0", None, False)
    ],
    *[
        (name, value)
        for name in ("amt", "lat", "long", "merch_lat", "merch_long")
        for value in (math.nan, math.inf, -math.inf)
    ],
]


@pytest.mark.parametrize(("name", "value"), WRONG)
def test_a_wrong_value_is_refused(name: str, value: object) -> None:
    with pytest.raises(EventError):
        decode(json.dumps({**FIELDS, name: value}).encode())


def test_a_number_too_large_for_a_float_is_refused() -> None:
    text = json.dumps(FIELDS).replace("0.30000000000000004", "1e999")
    with pytest.raises(EventError):
        decode(text.encode())


@pytest.mark.parametrize(
    "content",
    [None, b"", b"secret", b"\xff\xfe", b"[]", b"null", b"1", b"[" * 100_000, b"9" * 5000],
)
def test_what_is_not_an_event_is_refused(content: bytes | None) -> None:
    with pytest.raises(EventError):
        decode(content)


def test_the_limits_of_the_coordinates_are_allowed() -> None:
    corner = replace(
        EVENT, latitude=90.0, longitude=-180.0, merchant_latitude=-90.0, merchant_longitude=180.0
    )
    assert decode(encode(corner)) == corner


@pytest.mark.parametrize(
    "time",
    [
        datetime(2020, 1, 1, tzinfo=UTC),
        pd.Timestamp("2020-01-01"),
        pd.NaT,
    ],
)
def test_an_event_needs_an_exact_time_without_zone(time: datetime) -> None:
    with pytest.raises(EventError):
        replace(EVENT, time=time)


@pytest.mark.parametrize(
    ("column", "values"),
    [
        ("trans_date_trans_time", pd.Series([pd.NaT], dtype="datetime64[us]")),
        ("trans_date_trans_time", pd.Series(pd.to_datetime(["2020-01-01"]).as_unit("ns"))),
        ("trans_date_trans_time", pd.Series(pd.to_datetime(["2020-01-01"], utc=True))),
        ("trans_num", pd.Series([None], dtype="str")),
        ("category", pd.Series([None], dtype="str")),
        ("card_id", pd.Series([7.0])),
        ("card_id", pd.Series([None], dtype="Int64")),
        ("amt", pd.Series([np.nan])),
        ("lat", pd.Series([np.inf])),
    ],
)
def test_a_row_with_a_wrong_value_is_refused(column: str, values: pd.Series) -> None:
    row = synthetic_transactions().head(1).assign(**{column: values})
    with pytest.raises(EventError):
        events_of(row)


def test_errors_never_show_the_data() -> None:
    secrets = ["98765", "secret", "12:14:25", "aaaa"]
    contents = [json.dumps({**FIELDS, name: value}).encode() for name, value in WRONG]
    contents += [b'{"amt": 98765.4, "amt": 98765.4}', b'{"secret": 98765.4}', b"secret 98765"]
    for content in contents:
        with pytest.raises(EventError) as caught:
            decode(content)
        assert not any(secret in str(caught.value) for secret in secrets)
        # A traceback shows what is behind an error too, unless it is cut.
        assert caught.value.__cause__ is None
        assert caught.value.__suppress_context__ or caught.value.__context__ is None
