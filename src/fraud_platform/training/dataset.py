"""The splits with their features, checked against the manifest that the split wrote."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.features.schema import AMOUNT, CARD_ID, IS_FRAUD, TRANSACTION_TIME
from fraud_platform.ingestion.split import MANIFEST

TRAIN = "train"
VALIDATION = "validation"
TEST = "test"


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


def _read_split(folder: Path, name: str, expected_sha256: str) -> pd.DataFrame:
    path = folder / f"{name}.parquet"
    # Read once, so that the rows are the ones that were checked.
    content = path.read_bytes() if path.is_file() else b""
    if hashlib.sha256(content).hexdigest() != expected_sha256:
        raise TrainingDataError(f"{path.name} does not match {MANIFEST}, run the split again")
    return pd.read_parquet(BytesIO(content))


def _manifest_checksums(folder: Path, names: Sequence[str]) -> dict[str, str]:
    try:
        manifest = json.loads((folder / MANIFEST).read_bytes())
        return {name: str(manifest[name]["sha256"]) for name in names}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise TrainingDataError(f"{folder} has no valid {MANIFEST}, run the split") from error


def declared_checksums(folder: Path) -> dict[str, str]:
    """The checksum of every file, as the manifest gives it. No split is opened."""
    checksums = _manifest_checksums(folder, (TRAIN, VALIDATION, TEST))
    return {f"{name}.parquet": checksum for name, checksum in checksums.items()}


def load_training_data(folder: Path, *, include_test: bool) -> TrainingData:
    """Without `include_test` the test file is not even opened."""
    names: Sequence[str] = (TRAIN, VALIDATION, TEST) if include_test else (TRAIN, VALIDATION)
    checksums = _manifest_checksums(folder, names)
    frames = [_read_split(folder, name, checksums[name]) for name in names]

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
