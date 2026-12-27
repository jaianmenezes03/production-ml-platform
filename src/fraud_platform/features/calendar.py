"""Hour of the transaction. Each row depends only on itself."""

import pandas as pd

from fraud_platform.features.schema import TRANSACTION_TIME

HOUR = "hour_of_day"


def build_calendar(transactions: pd.DataFrame) -> pd.DataFrame:
    """Hour from 0 to 23, on the clock of the dataset. No transactions give no rows.

    The dataset names no timezone, so this may not be the local hour of the customer. Times with a
    timezone are refused, because converting them would need a choice the data does not support.
    """
    if list(transactions.columns).count(TRANSACTION_TIME) != 1:
        raise ValueError(f"{TRANSACTION_TIME} must be exactly one column")
    times = transactions[TRANSACTION_TIME]
    if not pd.api.types.is_datetime64_dtype(times.dtype):
        raise ValueError(f"{TRANSACTION_TIME} must be a datetime column without a timezone")
    if times.isna().any():
        raise ValueError(f"{TRANSACTION_TIME} must not have missing times")
    return pd.DataFrame({HOUR: times.dt.hour})
