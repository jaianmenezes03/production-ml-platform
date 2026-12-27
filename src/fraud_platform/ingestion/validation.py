"""Schema and consistency checks of the raw Sparkov files."""

import argparse
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd
from pandera.dtypes import is_datetime, is_int, is_string
from pandera.errors import SchemaError, SchemaErrorReason, SchemaErrors

from fraud_platform.features import schema
from fraud_platform.ingestion.download import DEFAULT_TARGET, SPARKOV_SHA256

logger = logging.getLogger(__name__)

RAW_COLUMNS = tuple(schema.RAW_SCHEMA.columns)
RAW_FILES = tuple(SPARKOV_SHA256)
# The source leaves the header of its row number empty, and pandas gives it this name.
ROW_NUMBER = "Unnamed: 0"
DATE_FORMATS = {
    schema.TRANSACTION_TIME: "%Y-%m-%d %H:%M:%S",
    schema.BIRTH_DATE: "%Y-%m-%d",
}
CHUNK_ROWS = 100_000
# Larger integers are not exact as floats, and no integer column comes close.
MAX_EXACT_INTEGER = 2**53


class DatasetValidationError(RuntimeError):
    """The raw data breaks the schema. Carries rules and counts, never values from the data."""

    def __init__(self, problems: Sequence[str]) -> None:
        self.problems = tuple(problems)
        super().__init__("\n- ".join(["The raw data is not valid", *self.problems]))


@dataclass(frozen=True)
class ValidationReport:
    rows: int
    frauds: int
    first_timestamp: datetime
    last_timestamp: datetime
    cards: int
    merchants: int


def _convert(values: "pd.Series[str]", name: str) -> pd.Series:
    """Convert text to the type in the schema. What cannot be read becomes a missing value."""
    dtype = schema.RAW_SCHEMA.columns[name].dtype
    if is_datetime(dtype):
        dates = pd.to_datetime(values, format=DATE_FORMATS[name], errors="coerce")
        return dates.astype("datetime64[us]")
    if is_string(dtype):
        return values
    numbers = pd.to_numeric(values, errors="coerce").astype("float64")
    if is_int(dtype):
        whole = numbers.where((numbers % 1 == 0) & (numbers.abs() < MAX_EXACT_INTEGER))
        return whole.astype("Int64")
    return numbers


def _header_problems(path: Path) -> list[str]:
    header = set(pd.read_csv(path, nrows=0).columns) - {ROW_NUMBER}
    problems = [f"column {name} is missing" for name in RAW_COLUMNS if name not in header]
    # A file without a header has a transaction in its place, so unknown names are only counted.
    if unexpected := len(header.difference(RAW_COLUMNS)):
        problems.append(f"unexpected columns ({unexpected})")
    return problems


def _read_rows(path: Path) -> pd.DataFrame:
    # Reading text in chunks keeps card numbers exact and lets unreadable numbers be counted.
    with pd.read_csv(
        path, dtype=str, keep_default_na=False, na_values=[""], chunksize=CHUNK_ROWS
    ) as chunks:
        typed = []
        for chunk in chunks:
            # With more fields than names, pandas moves the first ones to the index without failing.
            if not isinstance(chunk.index, pd.RangeIndex):
                raise pd.errors.ParserError("Rows have more fields than the header")
            typed.append(pd.DataFrame({name: _convert(chunk[name], name) for name in RAW_COLUMNS}))
    return pd.concat(typed, ignore_index=True)


def _read_file(path: Path) -> tuple[pd.DataFrame, list[str]]:
    if not path.is_file():
        return pd.DataFrame(), ["file not found"]
    try:
        if problems := _header_problems(path):
            return pd.DataFrame(), problems
        frame = _read_rows(path)
    except (pd.errors.ParserError, pd.errors.EmptyDataError, UnicodeDecodeError):
        return pd.DataFrame(), ["not a readable CSV file"]
    return frame, [] if len(frame) else ["no transactions"]


def load_transactions(source: Path) -> pd.DataFrame:
    """Read both raw files as one typed frame. The rules on its values are checked by `validate`."""
    frames: list[pd.DataFrame] = []
    problems: list[str] = []
    for name in RAW_FILES:
        frame, file_problems = _read_file(source / name)
        frames.append(frame)
        problems += [f"{name}: {problem}" for problem in file_problems]
    if problems:
        raise DatasetValidationError(problems)
    return pd.concat(frames, ignore_index=True)


def _describe(error: SchemaError) -> str:
    """Name the broken rule. The error also holds row values, which must not leave this function."""
    column = error.schema.name
    match error.reason_code:
        case SchemaErrorReason.COLUMN_NOT_IN_DATAFRAME:
            return f"column {error.failure_cases} is missing"
        case SchemaErrorReason.COLUMN_NOT_IN_SCHEMA:
            return "unexpected column"
        case SchemaErrorReason.WRONG_DATATYPE:
            return f"{column}: wrong type"
        case SchemaErrorReason.SERIES_CONTAINS_NULLS:
            return f"{column}: missing or unreadable ({len(error.failure_cases)} rows)"
    rule = f"{column}: {error.check.error}" if column else error.check.error
    if not isinstance(error.check_output, pd.Series):
        return f"{rule} (could not be checked)"
    return f"{rule} ({int((~error.check_output.astype(bool)).sum())} rows)"


def validate(transactions: pd.DataFrame) -> ValidationReport:
    problems: list[str] = []
    try:
        schema.RAW_SCHEMA.validate(transactions, lazy=True, inplace=True)
    except SchemaErrors as errors:
        problems = [_describe(error) for error in errors.schema_errors]
    # Raised out of the except block, so that the original error and its row values are not chained.
    if problems:
        raise DatasetValidationError(problems)
    if transactions.empty:
        raise DatasetValidationError(["no transactions"])
    times = transactions[schema.TRANSACTION_TIME]
    return ValidationReport(
        rows=len(transactions),
        frauds=int(transactions[schema.IS_FRAUD].sum()),
        first_timestamp=times.min().to_pydatetime(),
        last_timestamp=times.max().to_pydatetime(),
        cards=transactions[schema.CARD_NUMBER].nunique(),
        merchants=transactions[schema.MERCHANT].nunique(),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_TARGET)
    source: Path = parser.parse_args().source
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        report = validate(load_transactions(source))
    except DatasetValidationError as error:
        logger.error("%s", error)
        sys.exit(1)
    logger.info("Dataset is valid: %s", report)


if __name__ == "__main__":
    main()
