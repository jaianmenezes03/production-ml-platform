"""The splits with their features, checked against the manifest that the split wrote."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.features.schema import AMOUNT, CARD_ID, IS_FRAUD, TRANSACTION_TIME
from fraud_platform.ingestion.splits import TEST as TEST
from fraud_platform.ingestion.splits import TRAIN as TRAIN
from fraud_platform.ingestion.splits import VALIDATION as VALIDATION
from fraud_platform.ingestion.splits import SplitFileError, manifest_checksums, read_split


class TrainingDataError(RuntimeError):
    """The splits are missing or changed. Never carries values from the data."""


@dataclass(frozen=True)
class Examples:
    features: pd.DataFrame
    labels: NDArray[np.int64]
    amounts: NDArray[np.float64]
    card_ids: NDArray[np.int64]
    times: pd.Series

    def part(self, rows: slice) -> "Examples":
        return Examples(
            features=self.features.iloc[rows],
            labels=self.labels[rows],
            amounts=self.amounts[rows],
            card_ids=self.card_ids[rows],
            times=self.times.iloc[rows],
        )


@dataclass(frozen=True)
class TrainingData:
    splits: Mapping[str, Examples]
    checksums: Mapping[str, str]


def declared_checksums(folder: Path) -> dict[str, str]:
    """The checksum of every file, as the manifest gives it. No split is opened."""
    try:
        checksums = manifest_checksums(folder, (TRAIN, VALIDATION, TEST))
    except SplitFileError as error:
        raise TrainingDataError(str(error)) from error
    return {f"{name}.parquet": checksum for name, checksum in checksums.items()}


def load_training_data(folder: Path, *, include_test: bool) -> TrainingData:
    """Without `include_test` the test file is not even opened."""
    names: Sequence[str] = (TRAIN, VALIDATION, TEST) if include_test else (TRAIN, VALIDATION)
    try:
        checksums = manifest_checksums(folder, names)
        frames = [read_split(folder, name, checksums[name]) for name in names]
    except SplitFileError as error:
        raise TrainingDataError(str(error)) from error

    # Built together, because the history of a card goes on from one split to the next.
    transactions = pd.concat(frames, ignore_index=True)
    everything = Examples(
        features=build_model_inputs(transactions),
        labels=transactions[IS_FRAUD].to_numpy(dtype=np.int64),
        amounts=transactions[AMOUNT].to_numpy(dtype=np.float64),
        card_ids=transactions[CARD_ID].to_numpy(dtype=np.int64),
        times=transactions[TRANSACTION_TIME],
    )
    ends = np.cumsum([len(frame) for frame in frames]).tolist()
    splits = {
        name: everything.part(slice(end - len(frame), end))
        for name, frame, end in zip(names, frames, ends, strict=True)
    }
    return TrainingData(
        splits=splits,
        checksums={f"{name}.parquet": checksum for name, checksum in checksums.items()},
    )


def hold_out_latest(examples: Examples, percent: int) -> tuple[Examples, Examples]:
    """Cut by time. Tied transactions all go to the later part."""
    times = examples.times
    position = len(times) * (100 - percent) // 100
    cut = int(times.searchsorted(times.iloc[position], side="left"))
    parts = examples.part(slice(0, cut)), examples.part(slice(cut, None))
    if any(np.unique(part.labels).size < 2 for part in parts):
        raise TrainingDataError("Each part of the training period needs fraud and good rows")
    return parts
