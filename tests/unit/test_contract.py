import json
import math
import re
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from fraud_platform.features.history import CardTransaction
from fraud_platform.features.schema import CATEGORIES
from fraud_platform.registry.package import ModelPackage, PackageOrigin
from fraud_platform.registry.policy import Decision, DecisionPolicy
from fraud_platform.serving.contract import (
    MESSAGES,
    ErrorCode,
    ServiceError,
    answer_of,
    parse_request,
)
from fraud_platform.serving.openapi import TARGET, describe_api
from fraud_platform.serving.prediction import Prediction, ScoringRequest

GOOD: dict[str, Any] = {
    "transaction_id": "0123456789abcdef",
    "card_id": 5,
    "time": "2020-07-01T12:30:00",
    "amount": 12.5,
    "category": "travel",
    "latitude": 40.0,
    "longitude": -75.0,
    "merchant_latitude": 40.5,
    "merchant_longitude": -75.5,
}


def parse(**changes: object) -> ScoringRequest:
    return parse_request(json.dumps({**GOOD, **changes}).encode())


def problems_of(body: bytes) -> list[tuple[str | None, str]]:
    with pytest.raises(ServiceError) as error:
        parse_request(body)
    assert error.value.code is ErrorCode.INVALID_REQUEST
    assert error.value.__cause__ is None
    assert "SECRET" not in error.value.answer("id").model_dump_json()
    return [(problem.field, problem.problem) for problem in error.value.fields]


def test_each_field_goes_to_its_own_place() -> None:
    assert parse() == ScoringRequest(
        transaction=CardTransaction("0123456789abcdef", 5, datetime(2020, 7, 1, 12, 30), 12.5),
        category="travel",
        latitude=40.0,
        longitude=-75.0,
        merchant_latitude=40.5,
        merchant_longitude=-75.5,
    )


@pytest.mark.parametrize(
    ("time", "expected"),
    [
        ("2020-07-01T12:30:00.123456", datetime(2020, 7, 1, 12, 30, 0, 123456)),
        ("2020-07-01T12:30:00.5", datetime(2020, 7, 1, 12, 30, 0, 500000)),
    ],
)
def test_time_keeps_every_digit(time: str, expected: datetime) -> None:
    assert parse(time=time).transaction.time == expected


def test_valid_extremes_are_accepted() -> None:
    request = parse(
        card_id=2**63 - 1,
        amount=5e-324,
        latitude=-90,
        longitude=180,
        merchant_latitude=90,
        merchant_longitude=-180,
        transaction_id="x" * 64,
    )
    assert request.transaction.card_id == 2**63 - 1
    assert request.transaction.amount == 5e-324
    # A whole number in JSON is still a float here, as the model needs.
    assert type(request.latitude) is float
    assert parse(card_id=0, amount=7).transaction == CardTransaction(
        "0123456789abcdef", 0, datetime(2020, 7, 1, 12, 30), 7.0
    )


@pytest.mark.parametrize("category", CATEGORIES)
def test_every_category_is_accepted(category: str) -> None:
    assert parse(category=category).category == category


@pytest.mark.parametrize("name", GOOD)
def test_missing_or_null_field_is_named(name: str) -> None:
    rest = {key: value for key, value in GOOD.items() if key != name}
    assert problems_of(json.dumps(rest).encode()) == [(name, "missing")]
    assert [field for field, _ in problems_of(json.dumps({**GOOD, name: None}).encode())] == [name]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        *(("transaction_id", value) for value in ("", "x" * 65, "SECRET id", "SECRET\n", 5)),
        *(("card_id", value) for value in (-1, 2**63, 5.0, 5.5, "5", True)),
        *(("amount", value) for value in (0, -1, math.nan, math.inf, "12.5", True, 1e-400)),
        *(("category", value) for value in ("SECRET", "Travel", "", 1, ["travel"])),
        *(
            ("time", value)
            for value in (
                "SECRET",
                "2020-07-01",
                "2020-07-01 12:30:00",
                "2020-07-01T12:30",
                "2020-07-01T12:30:00Z",
                "2020-07-01T12:30:00+00:00",
                "2020-07-01T12:30:00.1234567",
                "2020-07-01T12:30:00\n",
                "2020-02-30T12:30:00",
                "2020-07-01T24:30:00",
                "٢٠٢٠-07-01T12:30:00",
                1593606600,
            )
        ),
        *(
            (name, value)
            for name, limit in (
                ("latitude", 90.0),
                ("longitude", 180.0),
                ("merchant_latitude", 90.0),
                ("merchant_longitude", 180.0),
            )
            for value in (
                math.nextafter(limit, math.inf),
                math.nextafter(-limit, -math.inf),
                math.nan,
                "12.5",
                True,
            )
        ),
    ],
)
def test_bad_value_is_refused_with_its_field_only(name: str, value: object) -> None:
    found = problems_of(json.dumps({**GOOD, name: value}).encode())
    assert [field for field, _ in found] == [name]
    assert all(re.fullmatch("[a-z_]+", problem) for _, problem in found)


def test_names_of_the_caller_never_come_back() -> None:
    body = json.dumps({**GOOD, "SECRET_1": 1, "SECRET_2": 2, "amount": -1}).encode()
    assert problems_of(body) == [("amount", "greater_than"), (None, "extra_forbidden")]


@pytest.mark.parametrize(
    "repeated", ['"amount": 12.5', '"amount": 99.0', '"amount": "SECRET"', '"amount": [[1]]']
)
def test_repeated_field_is_refused(repeated: str) -> None:
    text = json.dumps(GOOD)
    assert problems_of(f"{{{repeated}, {text[1:]}".encode()) == [(None, "repeated_field")]


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"SECRET",
        b"[]",
        b"null",
        b'"SECRET"',
        json.dumps([GOOD]).encode(),
        json.dumps(GOOD).encode() + b"SECRET",
        json.dumps(GOOD).encode("utf-16"),
        json.dumps(GOOD).replace("travel", "\xff").encode("latin-1"),
        b'{"amount": ' + b"[" * 3000,
        json.dumps(GOOD).replace("12.5", "9" * 5000).encode(),
    ],
)
def test_body_that_is_not_one_transaction_is_refused(body: bytes) -> None:
    assert len(problems_of(body)) == 1


@pytest.mark.parametrize("decline", [0.7, math.inf])
def test_answer_says_which_model_and_thresholds_decided(decline: float) -> None:
    origin = PackageOrigin(
        model_name="fraud-model",
        model_version=3,
        digest="d" * 64,
        run_id="a" * 32,
        git_commit="c" * 40,
    )
    policy = DecisionPolicy(review=0.1 + 0.2, decline=decline)
    package = ModelPackage(origin, policy, 0.5, MappingProxyType({}), None)
    latest = datetime(2020, 7, 1, 12, 30)
    prediction = Prediction(0.1 + 0.7, Decision.REVIEW)
    answer = json.loads(answer_of("id", prediction, latest, package).model_dump_json())
    assert answer == {
        "request_id": "id",
        "score": 0.1 + 0.7,
        "decision": "review",
        "thresholds": {"review": 0.1 + 0.2, "decline": None if math.isinf(decline) else decline},
        "model": {"name": "fraud-model", "version": 3, "digest": "d" * 64},
        "card_known": True,
        "latest_known_transaction": "2020-07-01T12:30:00",
    }
    unknown = answer_of("id", prediction, None, package)
    assert (unknown.card_known, unknown.latest_known_transaction) == (False, None)


def test_every_error_has_its_status_and_its_own_message() -> None:
    assert {code.value: code.status for code in ErrorCode} == {
        "unauthorized": 401,
        "not_found": 404,
        "method_not_allowed": 405,
        "request_incomplete": 408,
        "history_conflict": 409,
        "request_too_large": 413,
        "invalid_request": 422,
        "caller_limit": 429,
        "internal_error": 500,
        "not_ready": 503,
        "service_full": 503,
        "connections_busy": 503,
        "store_unavailable": 503,
        "prediction_late": 503,
    }
    assert set(MESSAGES) == set(ErrorCode)
    assert len(set(MESSAGES.values())) == len(ErrorCode)


def test_committed_description_is_the_one_of_the_code() -> None:
    committed = (Path(__file__).parents[2] / TARGET).read_text(encoding="utf-8")
    assert committed == describe_api(), "run: uv run python -m fraud_platform.serving.openapi"


def test_description_has_the_request_and_every_error() -> None:
    operation = json.loads(describe_api())["paths"]["/v1/predictions"]["post"]
    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert schema["required"] == list(GOOD)
    assert schema["additionalProperties"] is False
    assert schema["properties"]["category"]["enum"] == list(CATEGORIES)
    assert set(operation["responses"]) == {
        *("200", "401", "408", "409", "413", "422", "429", "500", "503")
    }
    assert operation["security"]
