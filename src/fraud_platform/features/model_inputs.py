"""The columns that a model receives, shared by training and serving."""

import pandas as pd

from fraud_platform.features.behaviour import build_behaviour_features
from fraud_platform.features.calendar import build_calendar
from fraud_platform.features.geography import build_geography
from fraud_platform.features.schema import AMOUNT, CATEGORY


def build_model_inputs(transactions: pd.DataFrame) -> pd.DataFrame:
    """Amount, category and every feature. Card history only covers the transactions received."""
    return add_behaviour(transactions, build_behaviour_features(transactions))


def add_behaviour(transactions: pd.DataFrame, behaviour: pd.DataFrame) -> pd.DataFrame:
    """The same columns, when the card history was calculated somewhere else, such as online."""
    return pd.concat(
        [
            transactions[[AMOUNT, CATEGORY]],
            behaviour,
            build_geography(transactions),
            build_calendar(transactions),
        ],
        axis="columns",
    )
