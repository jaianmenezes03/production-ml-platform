"""Chronological split of the validated transactions, without personal data."""

import argparse
import logging
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

from fraud_platform.features import schema
from fraud_platform.ingestion.download import DEFAULT_TARGET as DEFAULT_SOURCE
from fraud_platform.ingestion.download import file_sha256
from fraud_platform.ingestion.validation import (
    DatasetValidationError,
    load_transactions,
    validate,
)

logger = logging.getLogger(__name__)

DEFAULT_TARGET = Path("data/processed/sparkov")
TRAIN_PERCENT = 70
VALIDATION_PERCENT = 15
# Groups the history of a card and must never be a feature. The numbers grow with time, and cards
# seen for the first time late in the data are mostly the ones that contain only fraud.
CARD_ID = "card_id"
# An allow-list, so that a new column in the source is never written by accident.
COLUMNS = (
    schema.TRANSACTION_ID,
    schema.TRANSACTION_TIME,
    CARD_ID,
    schema.MERCHANT,
    schema.CATEGORY,
    schema.AMOUNT,
    schema.LATITUDE,
    schema.LONGITUDE,
    schema.MERCHANT_LATITUDE,
    schema.MERCHANT_LONGITUDE,
    schema.IS_FRAUD,
)


class DatasetSplitError(RuntimeError):
    """The splits cannot be made or written. Never carries values from the data."""


@dataclass(frozen=True)
class SplitSummary:
    rows: int
    frauds: int
    first_timestamp: datetime
    last_timestamp: datetime
    sha256: str


@dataclass(frozen=True)
class SplitReport:
    train: SplitSummary
    validation: SplitSummary
    test: SplitSummary


def _file_name(split: str) -> str:
    return f"{split}.parquet"


def _cut(times: pd.Series, percent: int) -> int:
    """Position of the first row after the cut. Tied transactions all go to the later split."""
    position = len(times) * percent // 100
    return int(times.searchsorted(times.iloc[position], side="left"))


def split_transactions(transactions: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Validate and cut by time. The order of the input rows does not change the result."""
    validate(transactions)
    kept = [name for name in COLUMNS if name != CARD_ID]
    ordered = transactions[[*kept, schema.CARD_NUMBER]].sort_values(
        [schema.TRANSACTION_TIME, schema.TRANSACTION_ID], ignore_index=True
    )
    ordered[CARD_ID] = pd.factorize(ordered[schema.CARD_NUMBER])[0]
    ordered = ordered[list(COLUMNS)].astype({CARD_ID: "int64", schema.IS_FRAUD: "int64"})

    times = ordered[schema.TRANSACTION_TIME]
    first_cut = _cut(times, TRAIN_PERCENT)
    second_cut = _cut(times, TRAIN_PERCENT + VALIDATION_PERCENT)
    splits = {
        "train": ordered.iloc[:first_cut],
        "validation": ordered.iloc[first_cut:second_cut],
        "test": ordered.iloc[second_cut:],
    }
    if any(split.empty for split in splits.values()):
        raise DatasetSplitError("Not enough transactions at different times to fill three splits")
    for name, split in splits.items():
        if not split[schema.IS_FRAUD].any():
            raise DatasetSplitError(f"The {name} split has no fraud")
    return {name: split.reset_index(drop=True) for name, split in splits.items()}


def _require_replaceable(target: Path) -> None:
    """The whole folder is replaced, so it must not hold anything that this module did not write."""
    if not target.exists():
        return
    if not target.is_dir():
        raise DatasetSplitError(f"{target} is not a folder")
    expected = {_file_name(split) for split in SplitReport.__dataclass_fields__}
    if any(path.name not in expected for path in target.iterdir()):
        raise DatasetSplitError(f"{target} has other files, choose an empty or new folder")


def _replace_folder(new: Path, target: Path, previous: Path) -> None:
    """Between the two moves the target does not exist, so it never holds a mix of files."""
    try:
        if target.exists():
            target.rename(previous)
        new.rename(target)
    except BaseException:
        if previous.exists() and not target.exists():
            previous.rename(target)
        raise


def _write(split: pd.DataFrame, path: Path) -> SplitSummary:
    split.to_parquet(path, engine="pyarrow", index=False)
    times = split[schema.TRANSACTION_TIME]
    return SplitSummary(
        rows=len(split),
        frauds=int(split[schema.IS_FRAUD].sum()),
        first_timestamp=times.iloc[0].to_pydatetime(),
        last_timestamp=times.iloc[-1].to_pydatetime(),
        sha256=file_sha256(path),
    )


def write_splits(source: Path, target: Path) -> SplitReport:
    """Write one Parquet file per split. The three appear together or not at all."""
    target = target.resolve()
    _require_replaceable(target)
    splits = split_transactions(load_transactions(source))
    target.parent.mkdir(parents=True, exist_ok=True)
    # Beside the target, because a folder can only be moved in one step inside the same disk.
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=f".{target.name}-") as name:
        new = Path(name) / "new"
        new.mkdir()
        report = SplitReport(
            **{split: _write(frame, new / _file_name(split)) for split, frame in splits.items()}
        )
        _replace_folder(new, target, Path(name) / "previous")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        report = write_splits(arguments.source, arguments.target)
    except (DatasetValidationError, DatasetSplitError) as error:
        logger.error("%s", error)
        sys.exit(1)
    for name, summary in vars(report).items():
        logger.info(
            "%s: %d rows, %d frauds, %s to %s, sha256 %s",
            name,
            summary.rows,
            summary.frauds,
            summary.first_timestamp,
            summary.last_timestamp,
            summary.sha256,
        )


if __name__ == "__main__":
    main()
