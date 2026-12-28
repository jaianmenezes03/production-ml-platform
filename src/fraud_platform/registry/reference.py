"""Made-up transactions that show if a model gives the same score somewhere else."""

from typing import Protocol

import numpy as np
import pandas as pd

from fraud_platform.features.model_inputs import build_model_inputs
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


class Classifier(Protocol):
    def predict_proba(self, features: pd.DataFrame) -> np.ndarray: ...


def reference_transactions() -> pd.DataFrame:
    """One card in order of time. The last one is scored, and the others are its history."""
    times = ["2020-01-06T09:15:00", "2020-01-20T18:40:00", "2020-01-21T22:05:00"]
    return pd.DataFrame(
        {
            TRANSACTION_ID: ["reference-1", "reference-2", "reference-3"],
            TRANSACTION_TIME: pd.Series(pd.to_datetime(times)).astype("datetime64[us]"),
            CARD_ID: [1, 1, 1],
            AMOUNT: [12.5, 48.2, 310.75],
            CATEGORY: pd.Series(["grocery_pos", "gas_transport", "shopping_net"], dtype="str"),
            LATITUDE: [40.0, 40.0, 40.0],
            LONGITUDE: [-75.0, -75.0, -75.0],
            MERCHANT_LATITUDE: [40.1, 39.8, 40.6],
            MERCHANT_LONGITUDE: [-75.2, -74.9, -75.7],
        }
    )


def reference_score(model: Classifier) -> float:
    """The score of the last one, from the code of the batch."""
    return float(model.predict_proba(build_model_inputs(reference_transactions()).tail(1))[0, 1])
