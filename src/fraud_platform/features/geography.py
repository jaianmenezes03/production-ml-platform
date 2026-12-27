"""Distance between the customer and the merchant. Each row depends only on itself."""

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from fraud_platform.features.schema import (
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
)

DISTANCE_KM = "distance_to_merchant_km"
# Mean radius of the Earth defined by the IUGG. The planet is treated as a sphere.
EARTH_RADIUS_KM = 6371.0088
MAX_LATITUDE = 90
MAX_LONGITUDE = 180


def _radians(transactions: pd.DataFrame, name: str, limit: int) -> NDArray[np.float64]:
    if list(transactions.columns).count(name) != 1:
        raise ValueError(f"{name} must be exactly one column")
    column = transactions[name]
    # Converting text would fail with a message that shows the value.
    if column.dtype.kind not in "iuf":
        raise ValueError(f"{name} must be a column of numbers")
    # Before any arithmetic, so that float32 gives the same distance as float64.
    degrees = column.to_numpy(dtype=np.float64, na_value=np.nan)
    # Asks what is valid, because every comparison with NaN is false.
    if not (np.abs(degrees) <= limit).all():
        raise ValueError(f"{name} must be present, finite and within {limit} degrees")
    return np.radians(degrees)


def build_geography(transactions: pd.DataFrame) -> pd.DataFrame:
    """Great-circle distance in kilometres. No transactions give no rows."""
    latitude = _radians(transactions, LATITUDE, MAX_LATITUDE)
    longitude = _radians(transactions, LONGITUDE, MAX_LONGITUDE)
    merchant_latitude = _radians(transactions, MERCHANT_LATITUDE, MAX_LATITUDE)
    merchant_longitude = _radians(transactions, MERCHANT_LONGITUDE, MAX_LONGITUDE)

    turn = merchant_longitude - longitude
    east = np.cos(merchant_latitude) * np.sin(turn)
    north = np.cos(latitude) * np.sin(merchant_latitude) - (
        np.sin(latitude) * np.cos(merchant_latitude) * np.cos(turn)
    )
    along = np.sin(latitude) * np.sin(merchant_latitude) + (
        np.cos(latitude) * np.cos(merchant_latitude) * np.cos(turn)
    )
    # The arcsine of the haversine formula loses precision near antipodes, and rounding can push it
    # out of its domain. The arctangent has neither problem.
    angle = np.arctan2(np.hypot(east, north), along)
    return pd.DataFrame({DISTANCE_KM: EARTH_RADIUS_KM * angle}, index=transactions.index)
