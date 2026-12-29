"""One transaction as it travels through the broker. It has no label."""

from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import ConfigDict, Field, ValidationError, model_validator

from fraud_platform.events.content import (
    FLOAT,
    WHOLE,
    Category,
    EventError,
    Message,
    Positive,
    Producer,
    RealTime,
    SimulatedTime,
    read,
    reason,
    write,
)
from fraud_platform.features.geography import MAX_LATITUDE, MAX_LONGITUDE
from fraud_platform.features.history import CardTransaction
from fraud_platform.features.schema import (
    AMOUNT,
    CARD_ID,
    CATEGORY,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
    TRANSACTION_ID,
    TRANSACTION_TIME,
)

# An allow-list in the order of the fields of TransactionEvent. The card id and the transaction id
# are there to find the history and the repetitions, and are never features.
COLUMNS = (
    TRANSACTION_ID,
    CARD_ID,
    TRANSACTION_TIME,
    AMOUNT,
    CATEGORY,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
)
DELIVERY = ("version", "sent_at", "producer")
# Version 1 does not have the field. Null is not a way to say it.
_ABSENT: Any = None
Latitude = Annotated[float, Field(ge=-MAX_LATITUDE, le=MAX_LATITUDE), FLOAT]
Longitude = Annotated[float, Field(ge=-MAX_LONGITUDE, le=MAX_LONGITUDE), FLOAT]


def _no_default(schema: dict[str, Any]) -> None:
    del schema["default"]


class TransactionMessage(Message):
    """Version 1 has no version, time of sending or producer. Version 2 has the three."""

    model_config = ConfigDict(
        json_schema_extra={
            "dependentRequired": {
                name: [other for other in DELIVERY if other != name] for name in DELIVERY
            }
        }
    )

    trans_num: str = Field(min_length=1)
    card_id: int
    trans_date_trans_time: SimulatedTime
    amt: Positive
    category: Category
    lat: Latitude
    long: Longitude
    merch_lat: Latitude
    merch_long: Longitude
    version: Annotated[Literal[2], WHOLE] = Field(default=_ABSENT, json_schema_extra=_no_default)
    sent_at: RealTime = Field(default=_ABSENT, json_schema_extra=_no_default)
    producer: Producer = Field(default=_ABSENT, json_schema_extra=_no_default)

    @model_validator(mode="after")
    def _all_or_nothing(self) -> Self:
        if len(self.model_fields_set & set(DELIVERY)) not in (0, len(DELIVERY)):
            raise ValueError("Version, sent_at and producer come together")
        return self


@dataclass(frozen=True)
class Delivery:
    """Who sent the event, and when on a real clock."""

    sent_at: datetime
    producer: str


@dataclass(frozen=True)
class TransactionEvent:
    transaction_id: str
    card_id: int
    time: datetime
    amount: float
    category: str
    latitude: float
    longitude: float
    merchant_latitude: float
    merchant_longitude: float
    # Version 1 has none.
    delivery: Delivery | None = None

    def __post_init__(self) -> None:
        self.message()
        try:
            self.card_transaction()
        except ValueError as error:
            raise EventError(str(error)) from None
        # Pydantic also accepts the text of numpy, which is another type.
        if type(self.category) is not str:
            raise EventError("The category must be text")

    @property
    def event_id(self) -> str:
        return self.transaction_id

    def card_transaction(self) -> CardTransaction:
        """The part that the history of the card keeps."""
        return CardTransaction(self.transaction_id, self.card_id, self.time, self.amount)

    def row(self) -> tuple[object, ...]:
        """The values of COLUMNS, without who sent them."""
        return (
            self.transaction_id,
            self.card_id,
            self.time,
            self.amount,
            self.category,
            self.latitude,
            self.longitude,
            self.merchant_latitude,
            self.merchant_longitude,
        )

    def message(self) -> TransactionMessage:
        fields = dict(zip(COLUMNS, self.row(), strict=True))
        if self.delivery is not None:
            sent = (2, self.delivery.sent_at, self.delivery.producer)
            fields |= zip(DELIVERY, sent, strict=True)
        try:
            return TransactionMessage.model_validate(fields)
        except ValidationError as error:
            raise EventError(reason(error)) from None


def encode(event: TransactionEvent) -> bytes:
    """Without a delivery, the bytes are the ones of version 1."""
    return write(event.message())


def decode(content: bytes | None) -> TransactionEvent:
    message = read(TransactionMessage, content)
    has_delivery = "version" in message.model_fields_set
    delivery = Delivery(message.sent_at, message.producer) if has_delivery else None
    values: list[Any] = [*(getattr(message, column) for column in COLUMNS), delivery]
    return TransactionEvent(*values)
