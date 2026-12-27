"""Chronological split of the validated transactions, without personal data."""

import argparse
import json
import logging
import sys
import tempfile
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path

import numpy as np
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
MANIFEST = "manifest.json"
# Groups the history of a card and must never be a feature. Numbers in order of appearance would
# reveal the label, because the cards that contain only fraud appear last, so they are shuffled.
CARD_ID = "card_id"
CARD_ID_SEED = 20190101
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


SPLITS = tuple(field.name for field in fields(SplitReport))


def _file_name(split: str) -> str:
    return f"{split}.parquet"


def _card_ids(card_numbers: pd.Series) -> np.ndarray:
    codes, cards = pd.factorize(card_numbers)
    return np.random.default_rng(CARD_ID_SEED).permutation(len(cards))[codes]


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
    ordered[CARD_ID] = _card_ids(ordered[schema.CARD_NUMBER])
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


def _is_replaceable(folder: Path) -> bool:
    """Whether the folder is empty or holds exactly what an earlier run wrote, unchanged."""
    if not folder.is_dir():
        return False
    entries = {path.name: path for path in folder.iterdir()}
    if not entries:
        return True
    if any(path.is_symlink() or not path.is_file() for path in entries.values()):
        return False
    try:
        manifest = json.loads(entries.pop(MANIFEST).read_bytes())
        listed = {_file_name(split): summary["sha256"] for split, summary in manifest.items()}
    except (KeyError, ValueError, TypeError, AttributeError):
        return False
    return listed.keys() == entries.keys() == {_file_name(split) for split in SPLITS} and all(
        file_sha256(path) == listed[name] for name, path in entries.items()
    )


def _refuse(target: Path) -> DatasetSplitError:
    return DatasetSplitError(
        f"{target} has content that this command did not write, choose an empty or new folder"
    )


def _replace_folder(new: Path, target: Path, previous: Path) -> None:
    """Between the two moves the target does not exist, so it never holds a mix of files."""
    try:
        if target.exists():
            target.rename(previous)
            # Checked again after the move, when nothing else can be added under the old name.
            if not _is_replaceable(previous):
                raise _refuse(target)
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


def _write_manifest(report: SplitReport, path: Path) -> None:
    # Only what comes from the data, so that equal runs write equal manifests.
    text = json.dumps(asdict(report), indent=2, default=datetime.isoformat)
    path.write_bytes(f"{text}\n".encode())


def write_splits(source: Path, target: Path) -> SplitReport:
    """Write one Parquet file per split and a manifest. They appear together or not at all."""
    target = target.resolve()
    if target.exists() and not _is_replaceable(target):
        raise _refuse(target)
    splits = split_transactions(load_transactions(source))
    target.parent.mkdir(parents=True, exist_ok=True)
    # Beside the target, because a folder can only be moved in one step inside the same disk.
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=f".{target.name}-") as name:
        new = Path(name) / "new"
        new.mkdir()
        report = SplitReport(
            **{split: _write(frame, new / _file_name(split)) for split, frame in splits.items()}
        )
        _write_manifest(report, new / MANIFEST)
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
