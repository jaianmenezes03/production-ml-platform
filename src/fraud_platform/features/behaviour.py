"""What a card did before each transaction, over past windows of time."""

import numpy as np
import pandas as pd

from fraud_platform.features.schema import AMOUNT, CARD_ID, TRANSACTION_ID, TRANSACTION_TIME

WINDOWS = {
    "1h": np.timedelta64(1, "h"),
    "1d": np.timedelta64(1, "D"),
    "7d": np.timedelta64(7, "D"),
    "30d": np.timedelta64(30, "D"),
}
# The label is not here on purpose. It is unknown when a transaction has to be scored.
REQUIRED = (TRANSACTION_ID, TRANSACTION_TIME, CARD_ID, AMOUNT)


def _require_valid(transactions: pd.DataFrame) -> None:
    """The messages name columns and never carry values from the data."""
    absent = [name for name in REQUIRED if name not in transactions.columns]
    if absent:
        raise ValueError(f"Missing columns: {', '.join(absent)}")
    if not transactions.columns.is_unique:
        raise ValueError("The columns have repeated names")
    for name in REQUIRED:
        if transactions[name].isna().any():
            raise ValueError(f"{name} has missing values")
    if not pd.api.types.is_datetime64_dtype(transactions[TRANSACTION_TIME]):
        raise ValueError(f"{TRANSACTION_TIME} must be a date and time without a time zone")
    amounts = transactions[AMOUNT]
    if not (pd.api.types.is_float_dtype(amounts) or pd.api.types.is_integer_dtype(amounts)):
        raise ValueError(f"{AMOUNT} must be a number")
    if not ((amounts > 0) & (amounts < np.inf)).all():
        raise ValueError(f"{AMOUNT} must be positive and finite")
    if transactions[TRANSACTION_ID].duplicated().any():
        raise ValueError(f"{TRANSACTION_ID} has repeated values")


def _starts(is_first: np.ndarray) -> np.ndarray:
    """For each row, the position of the first row of its group."""
    return np.maximum.accumulate(np.where(is_first, np.arange(is_first.size), 0))


def _first_since(
    times: np.ndarray, earliest: np.ndarray, low: np.ndarray, high: np.ndarray
) -> np.ndarray:
    """Binary search on all rows at once. First position in [low, high] not before `earliest`."""
    while (low < high).any():
        middle = (low + high) // 2
        is_before = times[middle] < earliest
        low, high = np.where(is_before, middle + 1, low), np.where(is_before, high, middle)
    return low


def _sums(amounts: np.ndarray, start: np.ndarray, end: np.ndarray) -> np.ndarray:
    """Add each slice on its own, because subtracting running totals would keep old rounding."""
    if not amounts.size:
        return amounts
    # Every second slice is the gap up to the next start, and is thrown away.
    slices = np.column_stack((start, end)).ravel()
    # An empty slice gives the amount at its start instead of zero.
    return np.where(end > start, np.add.reduceat(amounts, slices)[::2], 0.0)


def build_behaviour_features(transactions: pd.DataFrame) -> pd.DataFrame:
    """Count, sum and mean of the card in [t - window, t), and seconds since its last transaction.

    Only events in the input are known, so join the earlier splits before building a later one.
    Repeated index labels are accepted, because joined splits have them.
    """
    _require_valid(transactions)
    cards = pd.factorize(transactions[CARD_ID])[0]
    times = transactions[TRANSACTION_TIME].to_numpy()
    amounts = transactions[AMOUNT].to_numpy(dtype="float64")
    # Tied events are added in order of amount, so the order of the rows cannot change the rounding.
    order = np.lexsort((amounts, times, cards))
    cards, times, amounts = cards[order], times[order], amounts[order]

    is_new_card = np.append(True, cards[1:] != cards[:-1])[: cards.size]
    is_new_time = np.append(True, times[1:] != times[:-1])[: times.size]
    card_start = _starts(is_new_card)
    # Where the past of each row ends, which leaves out every event at the same time.
    past_end = _starts(is_new_card | is_new_time)

    features: dict[str, np.ndarray] = {}
    for label, window in WINDOWS.items():
        start = _first_since(times, times - window, card_start, past_end)
        count = past_end - start
        total = _sums(amounts, start, past_end)
        features[f"card_count_{label}"] = count
        features[f"card_amount_sum_{label}"] = total
        features[f"card_amount_mean_{label}"] = np.divide(
            total, count, out=np.full(total.size, np.nan), where=count > 0
        )
    elapsed = (times - times[past_end - 1]) / np.timedelta64(1, "s")
    features["card_seconds_since_last"] = np.where(past_end > card_start, elapsed, np.nan)

    original = np.empty_like(order)
    original[order] = np.arange(order.size)
    return pd.DataFrame(
        {name: values[original] for name, values in features.items()}, index=transactions.index
    )
