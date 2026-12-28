import json
from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest
from training_data import ROWS, synthetic_transactions, write_synthetic_splits

from fraud_platform.ingestion.download import file_sha256
from fraud_platform.ingestion.splits import SplitFileError, manifest_checksums, read_split


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return write_synthetic_splits(tmp_path / "splits")


def read_validation(folder: Path) -> pd.DataFrame:
    return read_split(
        folder, "validation", manifest_checksums(folder, ["validation"])["validation"]
    )


def declare(folder: Path, name: str) -> None:
    """Make the manifest agree with the file as it is now."""
    manifest = json.loads((folder / "manifest.json").read_bytes())
    manifest[name]["sha256"] = file_sha256(folder / f"{name}.parquet")
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_a_split_is_read_as_it_was_written(folder: Path) -> None:
    rows = slice(ROWS["train"], ROWS["train"] + ROWS["validation"])
    expected = synthetic_transactions().iloc[rows].reset_index(drop=True)
    pd.testing.assert_frame_equal(read_validation(folder), expected, check_exact=True)


def test_only_the_names_asked_for_are_needed_in_the_manifest(folder: Path) -> None:
    manifest = json.loads((folder / "manifest.json").read_bytes())
    del manifest["test"]
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert manifest_checksums(folder, ["train"]) == {"train": manifest["train"]["sha256"]}
    with pytest.raises(SplitFileError, match="no valid manifest"):
        manifest_checksums(folder, ["train", "test"])


def test_a_changed_or_missing_split_is_refused(folder: Path) -> None:
    path = folder / "validation.parquet"
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(SplitFileError, match=r"validation\.parquet does not match"):
        read_validation(folder)
    path.unlink()
    with pytest.raises(SplitFileError, match=r"validation\.parquet does not match"):
        read_validation(folder)


def test_the_rows_come_from_the_bytes_that_were_checked(
    folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = folder / "validation.parquet"
    read = pd.read_parquet

    def replace_then_read(source: Path | BytesIO) -> pd.DataFrame:
        read(path).assign(is_fraud=1).to_parquet(path)
        return read(source)

    monkeypatch.setattr(pd, "read_parquet", replace_then_read)
    assert read_validation(folder)["is_fraud"].nunique() == 2


def test_a_file_that_is_not_parquet_is_refused_even_when_the_manifest_agrees(folder: Path) -> None:
    (folder / "validation.parquet").write_bytes(b"not a table")
    declare(folder, "validation")
    with pytest.raises(SplitFileError, match=r"validation\.parquet cannot be read"):
        read_validation(folder)


@pytest.mark.parametrize("change", ["missing", "extra"])
def test_other_columns_are_refused_even_when_the_manifest_agrees(folder: Path, change: str) -> None:
    path = folder / "validation.parquet"
    frame = pd.read_parquet(path)
    frame = frame.drop(columns="amt") if change == "missing" else frame.assign(cc_num="1")
    frame.to_parquet(path)
    declare(folder, "validation")
    with pytest.raises(SplitFileError, match=r"validation\.parquet does not have the columns"):
        read_validation(folder)


# A file with broken metadata gives a KeyError with the text that is in it.
@pytest.mark.parametrize("error", [KeyError, TypeError, NotImplementedError, OSError])
def test_an_error_of_the_reader_is_refused_without_its_text(
    folder: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception]
) -> None:
    def fail(source: BytesIO) -> pd.DataFrame:
        raise error("secretvalue")

    monkeypatch.setattr(pd, "read_parquet", fail)
    with pytest.raises(SplitFileError, match="cannot be read") as caught:
        read_validation(folder)
    # Without the source lines of a traceback, which show this test.
    assert caught.value.__suppress_context__
    assert "secretvalue" not in str(caught.value)
