"""The columns that a model receives, shared by training and serving."""

import pandas as pd

from fraud_platform.features.behaviour import build_behaviour_features
from fraud_platform.features.calendar import build_calendar
from fraud_platform.features.geography import build_geography
from fraud_platform.features.schema import AMOUNT, CATEGORY


def build_model_inputs(transactions: pd.DataFrame) -> pd.DataFrame:
    """Amount, category and every feature. Card history only covers the transactions received."""
    return pd.concat(
        [
            transactions[[AMOUNT, CATEGORY]],
            build_behaviour_features(transactions),
            build_geography(transactions),
            build_calendar(transactions),
        ],
        axis="columns",
    )
