"""What became known about a transaction after it. Only a fraud, or its correction, sends one."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from fraud_platform.events.content import (
    WHOLE,
    Message,
    Producer,
    RealTime,
    SimulatedTime,
    TransactionId,
)


class LabelEvent(Message):
    version: Annotated[Literal[1], WHOLE]
    transaction_id: TransactionId
    revision: int = Field(
        ge=1, le=2**31 - 1, description="From 1 in each transaction. The highest one counts"
    )
    occurred_at: SimulatedTime = Field(
        description="When the fraud was confirmed, or the confirmation taken back"
    )
    known_at: SimulatedTime = Field(
        description="When the label arrived, on the same clock. Nothing may use it before this"
    )
    sent_at: RealTime
    producer: Producer
    status: Literal["confirmed_fraud", "withdrawn"] = Field(
        description="Withdrawn takes an earlier confirmation back"
    )

    @model_validator(mode="after")
    def _known_after_it_occurred(self) -> Self:
        if self.known_at < self.occurred_at:
            raise ValueError("A label cannot arrive before it occurred")
        return self

    @property
    def event_id(self) -> str:
        return f"{self.transaction_id}/{self.revision}"
