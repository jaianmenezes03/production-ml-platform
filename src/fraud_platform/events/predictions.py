"""One prediction, with everything that decided it."""

from typing import Annotated, Literal

from pydantic import Field

from fraud_platform.events.content import (
    WHOLE,
    Category,
    Message,
    NotNegative,
    Positive,
    Probability,
    Producer,
    RealTime,
    SimulatedTime,
    TransactionId,
    UniqueId,
)

# The store and the databases keep whole numbers in 64 bits.
MAX_INTEGER = 2**63 - 1


class ModelInputs(Message):
    """The features that the model saw. Null is a feature without a value, as for a new card."""

    amt: Positive
    category: Category
    card_count_1h: int = Field(ge=0)
    card_amount_sum_1h: NotNegative
    card_amount_mean_1h: Positive | None
    card_count_1d: int = Field(ge=0)
    card_amount_sum_1d: NotNegative
    card_amount_mean_1d: Positive | None
    card_count_7d: int = Field(ge=0)
    card_amount_sum_7d: NotNegative
    card_amount_mean_7d: Positive | None
    card_count_30d: int = Field(ge=0)
    card_amount_sum_30d: NotNegative
    card_amount_mean_30d: Positive | None
    card_seconds_since_last: Positive | None
    distance_to_merchant_km: NotNegative
    hour_of_day: int = Field(ge=0, le=23)


class PredictionEvent(Message):
    version: Annotated[Literal[1], WHOLE]
    request_id: UniqueId
    occurred_at: SimulatedTime = Field(description="The time of the transaction")
    sent_at: RealTime
    producer: Producer
    process_id: UniqueId = Field(description="New each time that the producer starts")
    sequence: int = Field(
        ge=1, le=MAX_INTEGER, description="From 1 in each process. A gap is a lost event"
    )
    transaction_id: TransactionId
    card_id: int = Field(ge=0, le=MAX_INTEGER)
    score: Probability
    decision: Literal["approve", "review", "decline"]
    review_threshold: Probability | None = Field(description="Null when this decision is off")
    decline_threshold: Probability | None = Field(description="Null when this decision is off")
    model_name: str = Field(min_length=1)
    model_version: int = Field(ge=1)
    model_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    latest_known_transaction: SimulatedTime | None = Field(
        description="The latest one in the history of the card. Null for a card without history"
    )
    features: ModelInputs

    @property
    def event_id(self) -> str:
        return self.request_id
