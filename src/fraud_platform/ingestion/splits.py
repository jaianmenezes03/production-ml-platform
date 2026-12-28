"""Reads the files that the split wrote, checked against its manifest."""

import hashlib
import json
from collections.abc import Iterable
from io import BytesIO
from pathlib import Path

import pandas as pd

from fraud_platform.ingestion.split import COLUMNS, MANIFEST

TRAIN = "train"
VALIDATION = "validation"
TEST = "test"


class SplitFileError(RuntimeError):
    """A file of the split is missing or changed. Never carries values from the data."""


def manifest_checksums(folder: Path, names: Iterable[str]) -> dict[str, str]:
    """The checksum of each split, as the manifest gives it. No split is opened."""
    try:
        manifest = json.loads((folder / MANIFEST).read_bytes())
        return {name: str(manifest[name]["sha256"]) for name in names}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SplitFileError(f"{folder} has no valid {MANIFEST}, run the split") from error


def read_split(folder: Path, name: str, expected_sha256: str) -> pd.DataFrame:
    path = folder / f"{name}.parquet"
    # Read once, so that the rows are the ones that were checked.
    content = path.read_bytes() if path.is_file() else b""
    if hashlib.sha256(content).hexdigest() != expected_sha256:
        raise SplitFileError(f"{path.name} does not match {MANIFEST}, run the split again")
    try:
        frame = pd.read_parquet(BytesIO(content))
    except (OSError, ValueError, LookupError, TypeError, NotImplementedError):
        # The original error could show what is in the file.
        raise SplitFileError(f"{path.name} cannot be read, run the split again") from None
    if set(frame.columns) != set(COLUMNS):
        raise SplitFileError(f"{path.name} does not have the columns of a split, run it again")
    return frame
