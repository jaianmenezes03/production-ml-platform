"""What the API receives and answers. No error carries a value of the request."""

import json
import math
import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    NaiveDatetime,
    ValidationError,
    WithJsonSchema,
)

from fraud_platform.features.geography import MAX_LATITUDE, MAX_LONGITUDE
from fraud_platform.features.history import CardTransaction
from fraud_platform.features.schema import CATEGORIES
from fraud_platform.registry.package import ModelPackage
from fraud_platform.registry.policy import Decision
from fraud_platform.serving.prediction import Prediction, ScoringRequest

TIME = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?$"
# The store keeps the card in 64 bits.
MAX_CARD_ID = 2**63 - 1


class ErrorCode(StrEnum):
    """The status is for any client, and the code says the exact cause."""

    status: int

    def __new__(cls, value: str, status: int) -> Self:
        member = str.__new__(cls, value)
        member._value_ = value
        member.status = status
        return member

    UNAUTHORIZED = "unauthorized", 401
    NOT_FOUND = "not_found", 404
    METHOD_NOT_ALLOWED = "method_not_allowed", 405
    REQUEST_INCOMPLETE = "request_incomplete", 408
    HISTORY_CONFLICT = "history_conflict", 409
    REQUEST_TOO_LARGE = "request_too_large", 413
    INVALID_REQUEST = "invalid_request", 422
    CALLER_LIMIT = "caller_limit", 429
    INTERNAL_ERROR = "internal_error", 500
    NOT_READY = "not_ready", 503
    SERVICE_FULL = "service_full", 503
    CONNECTIONS_BUSY = "connections_busy", 503
    STORE_UNAVAILABLE = "store_unavailable", 503
    PREDICTION_LATE = "prediction_late", 503


MESSAGES = {
    ErrorCode.UNAUTHORIZED: "The API key is missing or is not valid",
    ErrorCode.NOT_FOUND: "There is nothing at this address",
    ErrorCode.METHOD_NOT_ALLOWED: "This address does not accept the method",
    ErrorCode.REQUEST_INCOMPLETE: "The request did not arrive in time",
    ErrorCode.HISTORY_CONFLICT: (
        "The transaction is older than the latest one of the card, or is known with other values"
    ),
    ErrorCode.REQUEST_TOO_LARGE: "The request is too large",
    ErrorCode.INVALID_REQUEST: "The request is not valid",
    ErrorCode.CALLER_LIMIT: "This caller passed its own limit and should slow down",
    ErrorCode.INTERNAL_ERROR: "The service failed",
    ErrorCode.NOT_READY: "The model is not ready, or the service is stopping",
    ErrorCode.SERVICE_FULL: "Too many predictions are waiting",
    ErrorCode.CONNECTIONS_BUSY: "No connection to the history was free in time",
    ErrorCode.STORE_UNAVAILABLE: "The history of the card could not be read",
    ErrorCode.PREDICTION_LATE: "The prediction took too long",
}


class FieldProblem(BaseModel):
    field: str | None = Field(description="Null when it is not about one known field")
    problem: str = Field(description="A code, such as missing or greater_than")


class ErrorAnswer(BaseModel):
    code: ErrorCode
    message: str
    request_id: str
    fields: list[FieldProblem] = Field(description="Only for invalid_request")


class ServiceError(Exception):
    """Ends a request with an error."""

    def __init__(
        self,
        code: ErrorCode,
        fields: list[FieldProblem] | None = None,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(code.value)
        self.code = code
        self.fields = fields or []
        self.retry_after = retry_after

    def answer(self, request_id: str) -> ErrorAnswer:
        return ErrorAnswer(
            code=self.code,
            message=MESSAGES[self.code],
            request_id=request_id,
            fields=self.fields,
        )


def _to_time(value: object) -> datetime:
    # Pydantic alone would cut a seventh decimal, and accept other ways to write a time.
    if not isinstance(value, str) or not re.fullmatch(TIME, value):
        raise ValueError("The time is not written as expected")
    return datetime.fromisoformat(value)


def _known_category(value: str) -> str:
    if value not in CATEGORIES:
        raise ValueError("The category is not a known one")
    return value


Latitude = Annotated[float, Field(ge=-MAX_LATITUDE, le=MAX_LATITUDE)]
Longitude = Annotated[float, Field(ge=-MAX_LONGITUDE, le=MAX_LONGITUDE)]


class PredictionRequest(BaseModel):
    model_config = ConfigDict(
        strict=True, extra="forbid", allow_inf_nan=False, hide_input_in_errors=True
    )

    transaction_id: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,64}$")
    card_id: int = Field(ge=0, le=MAX_CARD_ID)
    time: Annotated[
        NaiveDatetime,
        BeforeValidator(_to_time),
        WithJsonSchema(
            {
                "type": "string",
                "pattern": TIME,
                "examples": ["2020-07-01T12:30:00"],
                "description": "Without time zone, as in the training data",
            }
        ),
    ]
    amount: float = Field(gt=0)
    category: Annotated[
        str,
        AfterValidator(_known_category),
        WithJsonSchema({"type": "string", "enum": list(CATEGORIES)}),
    ]
    latitude: Latitude
    longitude: Longitude
    merchant_latitude: Latitude
    merchant_longitude: Longitude

    def to_scoring(self) -> ScoringRequest:
        return ScoringRequest(
            transaction=CardTransaction(self.transaction_id, self.card_id, self.time, self.amount),
            category=self.category,
            latitude=self.latitude,
            longitude=self.longitude,
            merchant_latitude=self.merchant_latitude,
            merchant_longitude=self.merchant_longitude,
        )


class Thresholds(BaseModel):
    """A score equal to a threshold gets the stricter decision."""

    review: float | None = Field(description="Null when this decision is off")
    decline: float | None = Field(description="Null when this decision is off")


class ServedModel(BaseModel):
    name: str
    version: int
    digest: str


class ModelAnswer(BaseModel):
    model: ServedModel
    thresholds: Thresholds


class PredictionAnswer(BaseModel):
    request_id: str
    score: float = Field(ge=0, le=1, description="Probability of fraud, on simulated data")
    decision: Decision
    thresholds: Thresholds
    model: ServedModel
    card_known: bool = Field(description="False when the card has no history, as a new card")
    latest_known_transaction: datetime | None = Field(
        description="Time without time zone. An old one can mean that the history is behind"
    )


def parse_request(body: bytes) -> ScoringRequest:
    try:
        request = PredictionRequest.model_validate_json(body)
    except ValidationError as error:
        raise ServiceError(ErrorCode.INVALID_REQUEST, _problems(error)) from None
    # Pydantic keeps the last of two equal names, and the caller may have meant the first.
    try:
        json.loads(body, object_pairs_hook=_without_repeated)
    except ValueError:
        problem = FieldProblem(field=None, problem="repeated_field")
        raise ServiceError(ErrorCode.INVALID_REQUEST, [problem]) from None
    return request.to_scoring()


def answer_of(
    request_id: str, prediction: Prediction, latest: datetime | None, package: ModelPackage
) -> PredictionAnswer:
    served = model_of(package)
    return PredictionAnswer(
        request_id=request_id,
        score=prediction.score,
        decision=prediction.decision,
        thresholds=served.thresholds,
        model=served.model,
        card_known=latest is not None,
        latest_known_transaction=latest,
    )


def model_of(package: ModelPackage) -> ModelAnswer:
    origin, policy = package.origin, package.policy
    return ModelAnswer(
        model=ServedModel(
            name=origin.model_name, version=origin.model_version, digest=origin.digest
        ),
        thresholds=Thresholds(
            review=shown_threshold(policy.review), decline=shown_threshold(policy.decline)
        ),
    )


def shown_threshold(threshold: float) -> float | None:
    # JSON has no infinity.
    return None if math.isinf(threshold) else threshold


def _problems(error: ValidationError) -> list[FieldProblem]:
    """An unknown field has no name here, because the name came from the caller."""
    found = [
        FieldProblem(
            field=str(problem["loc"][0])
            if problem["loc"] and problem["loc"][0] in PredictionRequest.model_fields
            else None,
            problem=problem["type"],
        )
        for problem in error.errors(include_url=False, include_context=False, include_input=False)
    ]
    unknown = FieldProblem(field=None, problem="extra_forbidden")
    # One is enough, however many the caller sent.
    return [problem for problem in found if problem != unknown] + [unknown] * (unknown in found)


def _without_repeated(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("A name is repeated")
    return values
