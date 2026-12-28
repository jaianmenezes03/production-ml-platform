"""The score and the decision of one transaction. The reference for every faster version."""

from dataclasses import dataclass

import pandas as pd

from fraud_platform.features.geography import MAX_LATITUDE, MAX_LONGITUDE
from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.model_inputs import add_behaviour
from fraud_platform.features.schema import (
    AMOUNT,
    CATEGORIES,
    CATEGORY,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
    TRANSACTION_TIME,
)
from fraud_platform.registry.package import ModelPackage
from fraud_platform.registry.policy import Decision

# The pandas type of each type that MLflow writes in the signature of a model.
COLUMN_TYPES = {"double": "float64", "integer": "int32", "long": "int64", "string": "str"}


@dataclass(frozen=True, kw_only=True)
class ScoringRequest:
    """What a prediction needs besides the history of the card. Errors never carry its values."""

    transaction: CardTransaction
    category: str
    latitude: float
    longitude: float
    merchant_latitude: float
    merchant_longitude: float

    def __post_init__(self) -> None:
        # The encoder of the model would show an unknown category in its error.
        if type(self.category) is not str or self.category not in CATEGORIES:
            raise ValueError("The category is not a known one")
        for name, limit in (
            ("latitude", MAX_LATITUDE),
            ("longitude", MAX_LONGITUDE),
            ("merchant_latitude", MAX_LATITUDE),
            ("merchant_longitude", MAX_LONGITUDE),
        ):
            degrees = getattr(self, name)
            # Written so that NaN is refused.
            if not isinstance(degrees, float) or not abs(degrees) <= limit:
                raise ValueError(f"{name} must be a float within {limit} degrees")


@dataclass(frozen=True)
class Prediction:
    score: float
    decision: Decision


class Predictor:
    """One model with its thresholds. The steps are separate so that each one can be timed."""

    def __init__(self, package: ModelPackage) -> None:
        if not set(package.columns.values()) <= set(COLUMN_TYPES):
            raise ValueError("The model has a column of a type that is not supported")
        self._package = package
        self._columns = [(name, COLUMN_TYPES[kind]) for name, kind in package.columns.items()]

    def predict(self, request: ScoringRequest, history: CardHistory) -> Prediction:
        score = self.score(self.features(request, history))
        return Prediction(score, self._package.policy.decide(score))

    def features(self, request: ScoringRequest, history: CardHistory) -> pd.DataFrame:
        """One row, from the code of the batch. A conflict with the history is a ValueError."""
        row = pd.DataFrame(
            {
                TRANSACTION_TIME: pd.Series([request.transaction.time], dtype="datetime64[us]"),
                AMOUNT: [request.transaction.amount],
                CATEGORY: pd.Series([request.category], dtype="str"),
                LATITUDE: [request.latitude],
                LONGITUDE: [request.longitude],
                MERCHANT_LATITUDE: [request.merchant_latitude],
                MERCHANT_LONGITUDE: [request.merchant_longitude],
            }
        )
        return add_behaviour(row, history.features_of(request.transaction))

    def score(self, features: pd.DataFrame) -> float:
        """The probability of fraud, called as in training."""
        if len(features) != 1:
            raise ValueError("A prediction needs exactly one row")
        # The model finds columns by name and converts types, so it would accept a mistake.
        if [(name, str(kind)) for name, kind in features.dtypes.items()] != self._columns:
            raise ValueError("The features do not have the columns, order and types of the model")
        return float(self._package.model.predict_proba(features)[0, 1])
