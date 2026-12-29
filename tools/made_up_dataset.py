"""Writes made-up rows in the format of the raw files, for the workflow that follows the journey.

They take the place of the download. The rows are invented and nothing measured on them means
anything, but every command after the download accepts them.
"""

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from fraud_platform.features import schema
from fraud_platform.ingestion.download import DEFAULT_TARGET
from fraud_platform.ingestion.validation import DATE_FORMATS, RAW_FILES

logger = logging.getLogger(__name__)

SEED = 7
ROWS = 40_000
# As many as the real files have, so that docs/journey.md is right about the cards of the training
# split and card 621 exists.
CARDS, LATE_CARDS = 999, 16
# The clock of the file is seven years behind the one of the transactions.
FIRST, LAST = pd.Timestamp("2012-01-01"), pd.Timestamp("2013-12-31")
# Cards from here on have no transaction in the training split, which ends at 70% of the rows.
LATE_FROM = 0.9
# In these the fraud has a middle amount, and in the others a large one. A linear model cannot
# learn that, so its promotion is blocked.
MIDDLE = schema.CATEGORIES[::2]
MIDDLE_AMOUNTS, LARGE_AMOUNTS = (30, 80), (80, 250)
# Between good and fraud there is a doubt, or the model would never ask for a review.
DOUBT = 1.15


def _fraud_chance(amounts: np.ndarray, is_middle: np.ndarray) -> np.ndarray:
    low = np.where(is_middle, MIDDLE_AMOUNTS[0], LARGE_AMOUNTS[0])
    high = np.where(is_middle, MIDDLE_AMOUNTS[1], LARGE_AMOUNTS[1])
    inside = (amounts > low) & (amounts < high)
    near = (amounts > low / DOUBT) & (amounts < high * DOUBT)
    return np.select([inside, near], [0.99, 0.15], 0.0)


def made_up_transactions() -> pd.DataFrame:
    """Always the same, in order of time."""
    random = np.random.default_rng(SEED)
    seconds = np.sort(random.integers(0, int((LAST - FIRST).total_seconds()), ROWS))
    clock = pd.Series(FIRST + pd.to_timedelta(seconds, unit="s")).astype("datetime64[us]")
    cards = random.integers(0, CARDS - LATE_CARDS, ROWS)
    late = random.integers(int(ROWS * LATE_FROM), ROWS, LATE_CARDS * 20)
    cards[late] = random.integers(CARDS - LATE_CARDS, CARDS, len(late))
    categories = random.choice(schema.CATEGORIES, ROWS)
    amounts = random.lognormal(3.5, 1.5, ROWS).clip(1, 5000).round(2)
    chance = _fraud_chance(amounts, np.isin(categories, MIDDLE))
    latitudes = random.uniform(30, 45, CARDS).round(4)[cards]
    longitudes = random.uniform(-120, -75, CARDS).round(4)[cards]
    return pd.DataFrame(
        {
            schema.TRANSACTION_TIME: clock + schema.CLOCK_OFFSET,
            schema.CARD_NUMBER: pd.Series(cards + 4_000_000_000_000_000).astype("str"),
            schema.MERCHANT: "Made-up Shop",
            schema.CATEGORY: pd.Series(categories).astype("str"),
            schema.AMOUNT: amounts,
            schema.FIRST_NAME: "Made",
            schema.LAST_NAME: "Up",
            schema.GENDER: "F",
            schema.STREET: "1 Example Street",
            schema.CITY: "Example",
            schema.STATE: "NY",
            schema.ZIP_CODE: "10001",
            schema.LATITUDE: latitudes,
            schema.LONGITUDE: longitudes,
            schema.CITY_POPULATION: 1000,
            schema.JOB: "Example",
            schema.BIRTH_DATE: "1980-01-01",
            schema.TRANSACTION_ID: [f"{number:032x}" for number in range(ROWS)],
            schema.UNIX_TIME: clock.astype("datetime64[s]").astype("int64"),
            schema.MERCHANT_LATITUDE: (latitudes + random.uniform(-0.9, 0.9, ROWS)).round(6),
            schema.MERCHANT_LONGITUDE: (longitudes + random.uniform(-0.9, 0.9, ROWS)).round(6),
            schema.IS_FRAUD: (random.random(ROWS) < chance).astype("int64"),
        }
    )


def write_dataset(target: Path) -> None:
    """Never over other files, because the real ones have the same names."""
    paths = [target / name for name in RAW_FILES]
    if any(path.exists() for path in paths):
        raise FileExistsError(f"{target} already has a dataset, and it stays as it is")
    transactions = made_up_transactions()
    target.mkdir(parents=True, exist_ok=True)
    half = len(transactions) // 2
    for path, part in zip(paths, (transactions[:half], transactions[half:]), strict=True):
        part.to_csv(path, index=False, date_format=DATE_FORMATS[schema.TRANSACTION_TIME])
        logger.info("%s: %d made-up rows", path, len(part))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    target: Path = parser.parse_args().target
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        write_dataset(target)
    except FileExistsError as error:
        logger.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
