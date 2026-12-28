"""The score and the decision of one transaction.

The saved model is the reference. XGBoost is called directly, because the steps of scikit-learn
around it take over ten times longer than the trees.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from typing import Any

import numpy as np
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
# Of each score. One row is too little work to share, see benchmarks/model.json.
THREADS = 1
# It has no type information.
special = import_module("scipy.special")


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


class NativeXGBoost:
    """A calibrated XGBoost of the training, with the same scores as the saved model.

    A model with other steps is a ValueError, because leaving one out would change the scores.
    """

    def __init__(self, package: ModelPackage, threads: int = THREADS) -> None:
        encoder, category, numbers, classifier, calibrator = _steps_of(package)
        columns = list(package.columns)
        if sorted([category, *numbers]) != sorted(columns):
            raise ValueError("The model does not use exactly the columns of the package")
        self._category = columns.index(category)
        self._numbers = [columns.index(name) for name in numbers]
        self._places = {name: place for place, name in enumerate(encoder.categories_[0])}
        # A copy, so that the saved model keeps its own number of threads.
        self.trees = classifier.get_booster().copy()
        self.trees.set_param({"nthread": threads})
        self._slope, self._intercept = calibrator.a_, calibrator.b_

    def score(self, values: Sequence[Any]) -> float:
        """The probability of fraud from the values of one row, in the order of the columns."""
        place = self._places.get(values[self._category])
        if place is None:
            raise ValueError("The category is not one of the model")
        row = np.zeros((1, len(self._places) + len(self._numbers)))
        row[0, place] = 1
        row[0, len(self._places) :] = [values[number] for number in self._numbers]
        # In 32 bits, as scikit-learn does. With 64 one validation row got another decision.
        edge = np.finfo(np.float32).eps
        margin = special.logit(np.clip(self.uncalibrated(row), edge, np.float32(1) - edge))
        return float(special.expit(-(self._slope * margin + self._intercept))[0])

    def uncalibrated(self, row: np.ndarray) -> np.ndarray:
        """What the trees give to one row, in 32 bits."""
        found: np.ndarray = self.trees.inplace_predict(row)
        return found


def _steps_of(package: ModelPackage) -> tuple[Any, str, list[str], Any, Any]:
    """The encoder and its column, the other columns, the trees and the calibration."""
    model = package.model
    try:
        [calibrated] = model.calibrated_classifiers_
        [calibrator] = calibrated.calibrators
        [(_, columns), (_, classifier)] = calibrated.estimator.estimator.steps
        [(_, encoder, [category]), (_, _, numbers)] = columns.transformers_
        [_] = encoder.categories_
        is_known = (
            calibrated.method == "sigmoid"
            and list(model.classes_) == [0, 1]
            and classifier.objective == "binary:logistic"
            and np.isnan(classifier.missing)
            and classifier.early_stopping_rounds is None
            and encoder.drop is None
            and encoder.min_frequency is None
            and encoder.max_categories is None
            and columns.transformer_weights is None
            and [columns.transformers[1][1], columns.remainder] == ["passthrough", "drop"]
        )
    except (AttributeError, TypeError, ValueError) as error:
        raise ValueError("The steps of the model are not the ones of the training") from error
    if not is_known:
        raise ValueError("The steps of the model are not the ones of the training")
    return encoder, category, list(numbers), classifier, calibrator


class Predictor:
    """One model with its thresholds. The steps are separate so that each one can be timed."""

    def __init__(self, package: ModelPackage) -> None:
        if not set(package.columns.values()) <= set(COLUMN_TYPES):
            raise ValueError("The model has a column of a type that is not supported")
        self._package = package
        self._names = list(package.columns)
        self._types = [pd.api.types.pandas_dtype(COLUMN_TYPES[k]) for k in package.columns.values()]
        # Any other model is called as it was saved.
        is_xgboost = type(package.model.estimator.estimator[-1]).__name__ == "XGBClassifier"
        self._native = NativeXGBoost(package) if is_xgboost else None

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
        """The probability of fraud, the same that the saved model gives."""
        if len(features) != 1:
            raise ValueError("A prediction needs exactly one row")
        # The values are read by position, and the saved model converts types without an error.
        if list(features.columns) != self._names or features.dtypes.tolist() != self._types:
            raise ValueError("The features do not have the columns, order and types of the model")
        if self._native is None:
            return float(self._package.model.predict_proba(features)[0, 1])
        return self._native.score(features.to_numpy(dtype=object)[0])
