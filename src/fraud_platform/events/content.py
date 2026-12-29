"""How every event is checked, written and read. No error carries a value of an event."""

import json
from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    ValidationError,
    ValidationInfo,
    WithJsonSchema,
)

from fraud_platform.features.schema import CATEGORIES

_TIME = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}"


class EventError(ValueError):
    """The content is not a valid event. Never carries its values."""


class Message(BaseModel):
    """The fields of an event as they are in the topic, in the same order."""

    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, allow_inf_nan=False, hide_input_in_errors=True
    )


def _written(time: datetime) -> str:
    return time.isoformat(timespec="microseconds")


def _time(value: object, info: ValidationInfo) -> datetime:
    if info.mode == "json":
        try:
            time = datetime.fromisoformat(str(value))
        except ValueError:
            # The original message shows the value.
            raise ValueError("The time is not valid") from None
        # Only what `_written` gives. Other forms could drop digits or have no time of day.
        if _written(time) != value:
            raise ValueError("The time is not in the format of an event")
        return time
    # The exact type also refuses NaT, and the pandas time, whose nanoseconds would be lost.
    if type(value) is not datetime:
        raise ValueError("The time must be a datetime")
    return value


def _simulated(value: object, info: ValidationInfo) -> datetime:
    time = _time(value, info)
    if time.tzinfo is not None:
        raise ValueError("A simulated time has no time zone")
    return time


def _real(value: object, info: ValidationInfo) -> datetime:
    time = _time(value, info)
    if time.tzinfo is not UTC:
        raise ValueError("A real time is in UTC")
    return time


def _float(value: object) -> float:
    # Pydantic alone would accept a whole number, and the bytes would change on the way.
    if type(value) is not float:
        raise ValueError("The number must be a float")
    return value


def _whole(value: object) -> int:
    # In Python 1.0 and True are equal to 1, so a literal would accept them.
    if type(value) is not int:
        raise ValueError("The number must be whole")
    return value


def _known_category(value: str) -> str:
    if value not in CATEGORIES:
        raise ValueError("The category must be a known one")
    return value


SimulatedTime = Annotated[
    datetime,
    BeforeValidator(_simulated),
    PlainSerializer(_written),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": f"^{_TIME}$",
            "description": "On the clock of the data, without time zone",
        }
    ),
]
RealTime = Annotated[
    datetime,
    BeforeValidator(_real),
    PlainSerializer(_written),
    WithJsonSchema(
        {
            "type": "string",
            "pattern": rf"^{_TIME}\+00:00$",
            "description": "Real clock, in UTC",
        }
    ),
]
# The type is checked last here, so that the limits are right in the schema.
FLOAT = BeforeValidator(_float)
WHOLE = BeforeValidator(_whole)
Positive = Annotated[float, Field(gt=0), FLOAT]
NotNegative = Annotated[float, Field(ge=0), FLOAT]
Probability = Annotated[float, Field(ge=0, le=1), FLOAT]
Category = Annotated[
    str,
    AfterValidator(_known_category),
    WithJsonSchema({"type": "string", "enum": list(CATEGORIES)}),
]
# The same rule as the API.
TransactionId = Annotated[str, Field(pattern=r"^[A-Za-z0-9._:-]{1,64}$")]
# The hexadecimal form of a UUID.
UniqueId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
Producer = Annotated[
    str,
    Field(pattern=r"^[a-z][a-z0-9-]{0,62}$", description="The program that sent the event"),
]


def write(message: Message) -> bytes:
    """The same event always gives the same bytes, and Python writes floats without loss."""
    # A field that an earlier version does not have stays out, instead of becoming null.
    fields = message.model_dump(mode="json", exclude_unset=True)
    return json.dumps(fields, separators=(",", ":"), allow_nan=False).encode()


def read[M: Message](kind: type[M], content: bytes | None) -> M:
    if content is None:
        raise EventError("The event is empty")
    try:
        message = kind.model_validate_json(content)
    except ValidationError as error:
        raise EventError(reason(error)) from None
    try:
        json.loads(content, object_pairs_hook=_without_repetition)
    except EventError:
        raise
    except (ValueError, RecursionError):
        raise EventError("The event is not valid JSON") from None
    return message


def reason(error: ValidationError) -> str:
    """What is wrong, with the name of the field and never its value."""
    problem = error.errors(include_url=False, include_context=False, include_input=False)[0]
    if problem["type"] == "json_invalid":
        return "The event is not valid JSON"
    # The name of an unknown field came from outside, so it is not here.
    if problem["type"] in ("missing", "extra_forbidden", "model_type"):
        return "The content does not have the fields of an event"
    field = ".".join(map(str, problem["loc"]))
    return f"The event has a wrong value in {field}" if field else "The event breaks a rule"


def _without_repetition(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    # JSON would keep the last one in silence.
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise EventError("The event has a repeated field")
    return fields
