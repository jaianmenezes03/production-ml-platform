"""The contracts of the events, against the code and against the committed JSON Schemas."""

import copy
import json
import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
import pandas as pd
import pytest
from jsonschema import Draft202012Validator
from pydantic import Field, ValidationError
from training_data import synthetic_transactions

from fraud_platform.events import versions
from fraud_platform.events.content import EventError, Message, read, write
from fraud_platform.events.labels import LabelEvent
from fraud_platform.events.predictions import ModelInputs, PredictionEvent
from fraud_platform.events.transactions import Delivery, TransactionEvent, decode, encode
from fraud_platform.events.versions import (
    CONTRACTS,
    SCHEMAS,
    VersionError,
    changes_between,
    describe,
    write_schemas,
)
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.registry.policy import Decision

# Written by hand. Each one is an event that is already in a topic, so it never changes.
OLD_TRANSACTION = (
    b'{"trans_num":"0b242abb623afc578575680df30655b9","card_id":7,'
    b'"trans_date_trans_time":"2020-06-21T12:14:25.000000","amt":0.30000000000000004,'
    b'"category":"travel","lat":-0.0,"long":-179.99999999999997,"merch_lat":5e-324,'
    b'"merch_long":0.3333333333333333}'
)
TRANSACTION = (
    OLD_TRANSACTION[:-1]
    + b',"version":2,"sent_at":"2026-12-29T10:00:00.000001+00:00","producer":"replay-driver"}'
)
PREDICTION = (
    b'{"version":1,"request_id":"0123456789abcdef0123456789abcdef",'
    b'"occurred_at":"2021-03-04T05:06:07.000008","sent_at":"2026-12-29T10:00:00.000000+00:00",'
    b'"producer":"fraud-api","process_id":"fedcba9876543210fedcba9876543210","sequence":1,'
    b'"transaction_id":"T-1:a","card_id":0,"score":0.1,"decision":"approve",'
    b'"review_threshold":0.2,"decline_threshold":null,"model_name":"fraud-model",'
    b'"model_version":1,"model_digest":"'
    + b"d"
    * 64
    + b'","latest_known_transaction":null,"features":{"amt":12.5,"category":"travel",'
    b'"card_count_1h":0,"card_amount_sum_1h":0.0,"card_amount_mean_1h":null,'
    b'"card_count_1d":0,"card_amount_sum_1d":0.0,"card_amount_mean_1d":null,'
    b'"card_count_7d":2,"card_amount_sum_7d":3.5,"card_amount_mean_7d":1.75,'
    b'"card_count_30d":2,"card_amount_sum_30d":3.5,"card_amount_mean_30d":1.75,'
    b'"card_seconds_since_last":86401.5,"distance_to_merchant_km":0.0,"hour_of_day":5}}'
)
LABEL = (
    b'{"version":1,"transaction_id":"T-1:a","revision":1,'
    b'"occurred_at":"2021-03-10T00:00:00.000000","known_at":"2021-03-10T00:00:00.000000",'
    b'"sent_at":"2026-12-29T10:00:00.000000+00:00",'
    b'"producer":"labels","status":"confirmed_fraud"}'
)

type Change = tuple[str, object]
DROP = object()
NOT_TIMES = (
    None,
    1614834367,
    "2021-03-04",
    "2021-03-04 05:06:07.000008",
    "2021-03-04T05:06:07",
    "2021-03-04T05:06:07.0000089",
    "2021-03-04T05:06:07.000008Z",
)
SIMULATED = (*NOT_TIMES, "2021-03-04T05:06:07.000008+00:00")
REAL = (*NOT_TIMES, "2021-03-04T05:06:07.000008", "2021-03-04T05:06:07.000008+01:00")
NOT_NUMBERS = ("1.5", True, math.nan, math.inf, -math.inf)
NOT_WHOLE = (None, "1", True, 1.5)
NOT_HEXADECIMAL = (None, 5, "", "a" * 31, "a" * 33, "A" * 32, "g" * 32)
NOT_PRODUCERS = (None, 5, "", "Fraud", "9a", "a b", "a" * 64)
NOT_TRANSACTIONS = (None, 5, "", "a b", "a" * 65, "é")


def each(name: str, *values: object) -> list[Change]:
    return [(name, value) for value in values]


WRONG: dict[str, list[Change]] = {
    "transactions": [
        *each("trans_num", None, 5, ""),
        *each("card_id", *NOT_WHOLE),
        *each("trans_date_trans_time", *SIMULATED),
        *each("amt", None, 0.0, -1.5, *NOT_NUMBERS),
        *each("category", None, "secret", ["travel"]),
        *each("lat", None, 90.5, -90.5, *NOT_NUMBERS),
        *each("long", None, 180.5, -180.5, *NOT_NUMBERS),
        *each("merch_lat", None, 90.5, -90.5, *NOT_NUMBERS),
        *each("merch_long", None, 180.5, -180.5, *NOT_NUMBERS),
        *each("version", DROP, None, 1, 3, "2", True),
        *each("sent_at", DROP, *REAL),
        *each("producer", DROP, *NOT_PRODUCERS),
        *each("is_fraud", 1),
    ],
    "predictions": [
        *each("version", None, 0, 2, "1", True),
        *each("request_id", *NOT_HEXADECIMAL),
        *each("occurred_at", *SIMULATED),
        *each("sent_at", *REAL),
        *each("producer", *NOT_PRODUCERS),
        *each("process_id", *NOT_HEXADECIMAL),
        *each("sequence", 0, 2**63, *NOT_WHOLE),
        *each("transaction_id", *NOT_TRANSACTIONS),
        *each("card_id", -1, 2**63, *NOT_WHOLE),
        *each("score", None, -0.1, 1.1, *NOT_NUMBERS),
        *each("decision", None, "secret", "APPROVE"),
        *each("review_threshold", -0.1, 1.1, *NOT_NUMBERS),
        *each("decline_threshold", -0.1, 1.1, *NOT_NUMBERS),
        *each("model_name", None, 5, ""),
        *each("model_version", 0, *NOT_WHOLE),
        *each("model_digest", None, "d" * 63, "D" * 64),
        *each("latest_known_transaction", *SIMULATED[1:]),
        *each("features", None, [], {}),
        *each("features.amt", None, 0.0, *NOT_NUMBERS),
        *each("features.category", None, "secret"),
        *[
            change
            for window in ("1h", "1d", "7d", "30d")
            for change in (
                *each(f"features.card_count_{window}", -1, *NOT_WHOLE),
                *each(f"features.card_amount_sum_{window}", None, -0.5, *NOT_NUMBERS),
                *each(f"features.card_amount_mean_{window}", 0.0, *NOT_NUMBERS),
            )
        ],
        *each("features.card_seconds_since_last", 0.0, *NOT_NUMBERS),
        *each("features.distance_to_merchant_km", None, -0.5, *NOT_NUMBERS),
        *each("features.hour_of_day", -1, 24, *NOT_WHOLE),
        *each("features.secret", 1),
        *each("is_fraud", 1),
    ],
    "labels": [
        *each("version", None, 0, 2, "1", True),
        *each("transaction_id", *NOT_TRANSACTIONS),
        *each("revision", 0, 2**31, *NOT_WHOLE),
        *each("occurred_at", *SIMULATED),
        *each("known_at", *SIMULATED),
        *each("sent_at", *REAL),
        *each("producer", *NOT_PRODUCERS),
        *each("status", None, "good", "matured_legitimate"),
        *each("card_id", 7),
    ],
}
GOOD = {"transactions": TRANSACTION, "predictions": PREDICTION, "labels": LABEL}
READERS: dict[str, Callable[[bytes | None], object]] = {
    "transactions": decode,
    "predictions": lambda content: read(PredictionEvent, content),
    "labels": lambda content: read(LabelEvent, content),
}
NEVER_SHOWN = ("0b242abb", "secret", "2021-03", "T-1", "01234567", "dddd", "86401", "-179", "1.5")


def changed(content: bytes, name: str, value: object) -> dict[str, Any]:
    fields: dict[str, Any] = json.loads(content)
    *parents, last = name.split(".")
    place = fields
    for parent in parents:
        place = place[parent]
    if value is DROP:
        del place[last]
    else:
        place[last] = value
    return fields


def committed(name: str, version: int) -> dict[str, Any]:
    text = (SCHEMAS / name / f"v{version}.json").read_text(encoding="utf-8")
    schema: dict[str, Any] = json.loads(text)
    return schema


def refuse(name: str, content: bytes | None) -> str:
    with pytest.raises(EventError) as caught:
        READERS[name](content)
    # A traceback shows what is behind an error too, unless it is cut.
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ or caught.value.__context__ is None
    assert not any(value in str(caught.value) for value in NEVER_SHOWN)
    return str(caught.value)


def test_every_event_that_is_already_in_a_topic_is_still_read() -> None:
    assert encode(decode(OLD_TRANSACTION)) == OLD_TRANSACTION
    assert encode(decode(TRANSACTION)) == TRANSACTION
    assert write(read(PredictionEvent, PREDICTION)) == PREDICTION
    assert write(read(LabelEvent, LABEL)) == LABEL


def test_both_versions_of_a_transaction_give_the_same_values() -> None:
    old, new = decode(OLD_TRANSACTION), decode(TRANSACTION)
    assert old.delivery is None
    sent = datetime(2026, 12, 29, 10, 0, 0, 1, tzinfo=UTC)
    assert new.delivery == Delivery(sent, "replay-driver")
    assert old.row() == new.row()
    assert old.card_transaction() == new.card_transaction()
    assert old.time == datetime(2020, 6, 21, 12, 14, 25)


def test_every_event_has_its_own_id() -> None:
    assert decode(OLD_TRANSACTION).event_id == "0b242abb623afc578575680df30655b9"
    assert decode(TRANSACTION).event_id == "0b242abb623afc578575680df30655b9"
    assert read(PredictionEvent, PREDICTION).event_id == "0123456789abcdef0123456789abcdef"
    label = read(LabelEvent, LABEL)
    corrected = read(LabelEvent, json.dumps(changed(LABEL, "revision", 2)).encode())
    assert (label.event_id, corrected.event_id) == ("T-1:a/1", "T-1:a/2")


def test_times_are_read_on_their_own_clock() -> None:
    event = read(PredictionEvent, PREDICTION)
    assert event.occurred_at == datetime(2021, 3, 4, 5, 6, 7, 8)
    assert event.sent_at == datetime(2026, 12, 29, 10, tzinfo=UTC)
    known = json.dumps(
        changed(PREDICTION, "latest_known_transaction", "2021-03-03T00:00:00.000000")
    ).encode()
    assert read(PredictionEvent, known).latest_known_transaction == datetime(2021, 3, 3)


@pytest.mark.parametrize("name", GOOD)
def test_the_schema_accepts_what_the_code_accepts(name: str) -> None:
    schema = committed(name, CONTRACTS[name][1])
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(json.loads(GOOD[name]))


@pytest.mark.parametrize(
    ("name", "field", "value"),
    [(name, field, value) for name, changes in WRONG.items() for field, value in changes],
)
def test_a_broken_event_is_refused(name: str, field: str, value: object) -> None:
    fields = changed(GOOD[name], field, value)
    refuse(name, json.dumps(fields).encode())
    # JSON has no NaN or infinity, so a schema has nothing to say about them.
    if not (isinstance(value, float) and not math.isfinite(value)):
        assert not Draft202012Validator(committed(name, CONTRACTS[name][1])).is_valid(fields)


@pytest.mark.parametrize("name", GOOD)
def test_every_rule_has_a_broken_example(name: str) -> None:
    schema = committed(name, CONTRACTS[name][1])
    fields = set(schema["properties"])
    if name == "predictions":
        inputs = schema["$defs"]["ModelInputs"]["properties"]
        fields |= {f"features.{inner}" for inner in inputs}
    assert fields <= {field for field, _ in WRONG[name]}


@pytest.mark.parametrize("name", GOOD)
def test_every_required_field_is_missed(name: str) -> None:
    schema = committed(name, CONTRACTS[name][1])
    required = list(schema["required"])
    if name == "predictions":
        required += [f"features.{field}" for field in schema["$defs"]["ModelInputs"]["required"]]
        assert len(required) == 18 + 17
    for field in required:
        fields = changed(GOOD[name], field, DROP)
        assert "fields of an event" in refuse(name, json.dumps(fields).encode())
        assert not Draft202012Validator(schema).is_valid(fields)


@pytest.mark.parametrize(
    ("name", "field"),
    [
        ("transactions", "amt"),
        ("transactions", "lat"),
        ("predictions", "score"),
        ("predictions", "review_threshold"),
        ("predictions", "features.amt"),
        ("predictions", "features.card_amount_sum_7d"),
        ("predictions", "features.card_amount_mean_7d"),
    ],
)
def test_a_float_without_a_decimal_point_is_refused(name: str, field: str) -> None:
    # JSON Schema cannot tell 1 from 1.0, and the bytes would change on the way.
    assert field in refuse(name, json.dumps(changed(GOOD[name], field, 1)).encode())


@pytest.mark.parametrize("field", ["version", "revision"])
def test_a_whole_number_with_a_decimal_point_is_refused(field: str) -> None:
    assert field in refuse("labels", json.dumps(changed(LABEL, field, 1.0)).encode())


def test_a_label_cannot_arrive_before_it_occurred() -> None:
    early = changed(LABEL, "known_at", "2021-03-09T23:59:59.999999")
    assert "breaks a rule" in refuse("labels", json.dumps(early).encode())
    late = json.dumps(changed(LABEL, "known_at", "2021-03-13T00:00:00.000000")).encode()
    assert read(LabelEvent, late).known_at == datetime(2021, 3, 13)


def test_a_wrong_time_is_not_shown_by_the_model_either() -> None:
    fields = changed(LABEL, "occurred_at", "secret")
    with pytest.raises(ValidationError) as caught:
        LabelEvent.model_validate_json(json.dumps(fields))
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize("position", [0, 4])
def test_text_of_another_type_cannot_be_an_event(position: int) -> None:
    values = list(decode(OLD_TRANSACTION).row())
    values[position] = np.str_(values[position])
    build: Callable[..., TransactionEvent] = TransactionEvent
    with pytest.raises(EventError):
        build(*values)


def test_a_date_that_does_not_exist_is_refused() -> None:
    fields = changed(LABEL, "occurred_at", "2021-02-30T00:00:00.000000")
    assert "occurred_at" in refuse("labels", json.dumps(fields).encode())


@pytest.mark.parametrize("name", GOOD)
@pytest.mark.parametrize(
    "content",
    [None, b"", b"secret", b"\xff\xfe", b"[]", b"null", b"1", b"[" * 100_000, b"9" * 5000],
)
def test_what_is_not_an_event_is_refused(name: str, content: bytes | None) -> None:
    refuse(name, content)


def test_the_error_says_when_the_content_is_not_an_event() -> None:
    assert refuse("labels", None) == "The event is empty"
    assert refuse("labels", b"secret") == "The event is not valid JSON"
    assert refuse("labels", b"[]") == "The content does not have the fields of an event"


def test_a_repeated_field_is_refused_at_any_depth() -> None:
    assert "repeated" in refuse("labels", LABEL[:-1] + b',"revision":1}')
    assert "repeated" in refuse("predictions", PREDICTION[:-2] + b',"hour_of_day":5}}')


def test_the_name_of_an_unknown_field_is_not_shown() -> None:
    refuse("labels", LABEL[:-1] + b',"secret":1}')
    refuse("predictions", PREDICTION[:-2] + b',"secret":1}}')


@pytest.mark.parametrize(
    "delivery",
    [
        Delivery(datetime(2026, 12, 29), "replay"),
        Delivery(datetime(2026, 12, 29, tzinfo=timezone(timedelta(hours=1))), "replay"),
        Delivery(pd.Timestamp("2026-12-29", tz="UTC"), "replay"),
        Delivery(datetime(2026, 12, 29, tzinfo=UTC), "Secret"),
    ],
)
def test_a_wrong_delivery_cannot_be_built(delivery: Delivery) -> None:
    values = decode(OLD_TRANSACTION).row()
    build: Callable[..., TransactionEvent] = TransactionEvent
    with pytest.raises(EventError):
        build(*values, delivery)


def test_a_wrong_event_cannot_be_built_and_its_error_has_no_value() -> None:
    fields = {**dict(read(LabelEvent, LABEL)), "status": "secret"}
    with pytest.raises(ValidationError) as caught:
        LabelEvent.model_validate(fields)
    assert "secret" not in str(caught.value)
    # Text is only for what comes from a topic.
    with pytest.raises(ValidationError):
        LabelEvent.model_validate({**fields, "status": "withdrawn", "occurred_at": "2021-03-10"})


def test_the_features_are_all_the_ones_of_the_model() -> None:
    inputs = build_model_inputs(synthetic_transactions())
    assert list(ModelInputs.model_fields) == list(inputs.columns)
    assert len(inputs) > 0
    for row in inputs.to_dict("records"):
        values = {name: None if pd.isna(value) else value for name, value in row.items()}
        assert dict(ModelInputs.model_validate(values)) == values


def test_the_decisions_are_the_ones_of_the_service() -> None:
    decisions = committed("predictions", 1)["properties"]["decision"]["enum"]
    assert decisions == [decision.value for decision in Decision]


@pytest.mark.parametrize("name", CONTRACTS)
def test_the_published_schema_is_the_one_of_the_code(name: str) -> None:
    kind, version = CONTRACTS[name]
    assert committed(name, version) == describe(kind), (
        "raise the version, then run: uv run python -m fraud_platform.events.versions"
    )


@pytest.mark.parametrize("name", CONTRACTS)
def test_each_version_only_adds_optional_fields(name: str) -> None:
    latest = CONTRACTS[name][1]
    files = {f"v{version}.json" for version in range(1, latest + 1)}
    assert {path.name for path in (SCHEMAS / name).iterdir()} == files
    for version in range(1, latest):
        assert changes_between(committed(name, version), committed(name, version + 1)) == []


def test_the_first_version_of_a_transaction_is_the_one_of_phase_3() -> None:
    first = Draft202012Validator(committed("transactions", 1))
    assert first.is_valid(json.loads(OLD_TRANSACTION))
    assert not first.is_valid(json.loads(TRANSACTION))
    second = Draft202012Validator(committed("transactions", 2))
    assert second.is_valid(json.loads(OLD_TRANSACTION))


class Inner(Message):
    size: int


class Body(Message):
    amount: float
    note: str = ""
    inner: Inner


class First(Body):
    version: Literal[1]


def edited(edit: Callable[[dict[str, Any]], object]) -> list[str]:
    old = describe(First)
    new = copy.deepcopy(old)
    edit(new)
    return changes_between(old, new)


@pytest.mark.parametrize(
    ("edit", "found"),
    [
        (lambda new: new["properties"].update(added={"type": "string"}), []),
        (lambda new: new["properties"].update(version={"type": "integer", "enum": [1, 2]}), []),
        *[
            (
                lambda new, field=field: new["properties"].update(version=field),
                ["an earlier version is not accepted"],
            )
            for field in (
                {"type": "integer", "const": 2},
                {"type": "integer", "enum": [2, 3]},
                {"type": "string", "enum": [1, 2]},
                {"type": "integer"},
            )
        ],
        (lambda new: new["$defs"]["Inner"]["properties"].update(added={"type": "string"}), []),
        (lambda new: new.update(dependentRequired={"added": ["other"]}), []),
        (lambda new: new.update(description="Other words"), []),
        (lambda new: new["properties"].pop("note"), ["note was removed"]),
        (lambda new: new["properties"]["amount"].update(type="string"), ["amount changed"]),
        (lambda new: new["properties"]["amount"].update(minimum=0), ["amount changed"]),
        (lambda new: new["required"].append("note"), ["note became required"]),
        (lambda new: new["required"].append("added"), ["added became required"]),
        (lambda new: new["required"].remove("amount"), ["amount became optional"]),
        (
            lambda new: new.update(dependentRequired={"note": ["amount"]}),
            ["the fields that come together changed"],
        ),
        (
            lambda new: new.update(additionalProperties=True),
            ["a rule of the whole event changed"],
        ),
        (
            lambda new: new["$defs"]["Inner"]["properties"]["size"].update(type="number"),
            ["Inner: size changed"],
        ),
    ],
)
def test_only_an_optional_field_can_be_added(
    edit: Callable[[dict[str, Any]], object], found: list[str]
) -> None:
    assert edited(edit) == found


def test_a_renamed_field_is_one_removed() -> None:
    def rename(new: dict[str, Any]) -> None:
        new["properties"]["value"] = new["properties"].pop("amount")
        new["required"] = ["value", "inner", "version"]

    assert edited(rename) == ["amount was removed", "value became required"]


def test_a_published_version_is_never_written_again(tmp_path: Path) -> None:
    target = tmp_path / "events" / "v1.json"
    assert write_schemas(tmp_path, {"events": (First, 1)}) == [target]
    before = target.read_bytes()
    assert b"\r" not in before
    assert write_schemas(tmp_path, {"events": (First, 1)}) == []

    class Longer(Body):
        version: Literal[1, 2]
        added: str = ""

    with pytest.raises(VersionError, match="events changed, and version 1 is already published"):
        write_schemas(tmp_path, {"events": (Longer, 1)})
    assert write_schemas(tmp_path, {"events": (Longer, 2)}) == [tmp_path / "events" / "v2.json"]
    assert target.read_bytes() == before


def test_a_change_that_needs_a_new_topic_writes_nothing(tmp_path: Path) -> None:
    write_schemas(tmp_path, {"events": (First, 1)})

    class Stricter(First):
        amount: Annotated[float, Field(gt=0)]

    with pytest.raises(VersionError, match="events needs a new topic: amount changed"):
        write_schemas(tmp_path, {"others": (First, 1), "events": (Stricter, 2)})
    assert [path.name for path in tmp_path.rglob("*.json")] == ["v1.json"]


def test_a_version_cannot_be_skipped(tmp_path: Path) -> None:
    with pytest.raises(VersionError, match="events has no version 1"):
        write_schemas(tmp_path, {"events": (First, 2)})


def test_the_command_says_why_it_refuses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert versions.main() == 0
    assert capsys.readouterr().out == ""

    def refused() -> list[Path]:
        raise VersionError("labels changed")

    monkeypatch.setattr(versions, "write_schemas", refused)
    assert versions.main() == 1
    assert capsys.readouterr().err == "labels changed\n"
