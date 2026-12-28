import json
from io import BytesIO
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from training_data import ROWS, synthetic_transactions, write_synthetic_splits

from fraud_platform.ingestion.download import file_sha256
from fraud_platform.training.dataset import (
    Examples,
    TrainingDataError,
    declared_checksums,
    hold_out_latest,
    load_training_data,
)


@pytest.fixture
def splits(tmp_path: Path) -> Path:
    return write_synthetic_splits(tmp_path / "splits")


def test_each_split_keeps_its_own_rows(splits: Path) -> None:
    data = load_training_data(splits, include_test=True)
    whole = synthetic_transactions()
    start = 0
    for name, rows in ROWS.items():
        expected = whole.iloc[start : start + rows]
        part = data.splits[name]
        np.testing.assert_array_equal(part.amounts, expected["amt"])
        np.testing.assert_array_equal(part.labels, expected["is_fraud"])
        np.testing.assert_array_equal(part.card_ids, expected["card_id"])
        np.testing.assert_array_equal(part.features["amt"], expected["amt"])
        start += rows


def test_history_goes_on_from_one_split_to_the_next(splits: Path) -> None:
    data = load_training_data(splits, include_test=False)
    whole = synthetic_transactions()
    row = ROWS["train"]
    time = whole["trans_date_trans_time"]
    earlier = (
        (whole["card_id"] == whole.loc[row, "card_id"])
        & (time < time[row])
        & (time >= time[row] - pd.Timedelta(days=30))
    )
    assert earlier.sum() > 0
    assert data.splits["validation"].features["card_count_30d"].iloc[0] == earlier.sum()


def test_the_test_split_is_not_opened_unless_asked(splits: Path) -> None:
    (splits / "test.parquet").unlink()
    data = load_training_data(splits, include_test=False)
    assert set(data.splits) == {"train", "validation"}
    assert set(data.checksums) == {"train.parquet", "validation.parquet"}
    with pytest.raises(TrainingDataError, match=r"test\.parquet does not match"):
        load_training_data(splits, include_test=True)


def test_every_checksum_is_known_without_opening_a_split(splits: Path) -> None:
    manifest = json.loads((splits / "manifest.json").read_bytes())
    for name in ROWS:
        (splits / f"{name}.parquet").unlink()
    assert declared_checksums(splits) == {
        f"{name}.parquet": manifest[name]["sha256"] for name in ("train", "validation", "test")
    }
    del manifest["test"]
    (splits / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(TrainingDataError, match="no valid manifest"):
        declared_checksums(splits)


def test_a_changed_split_is_refused(splits: Path) -> None:
    with (splits / "validation.parquet").open("ab") as file:
        file.write(b"x")
    with pytest.raises(TrainingDataError, match=r"validation\.parquet does not match"):
        load_training_data(splits, include_test=False)


def test_the_rows_come_from_the_file_that_was_checked(
    splits: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = splits / "train.parquet"
    read = pd.read_parquet

    def replace_then_read(source: Path | BytesIO) -> pd.DataFrame:
        read(path).assign(is_fraud=1).to_parquet(path)
        return read(source)

    monkeypatch.setattr(pd, "read_parquet", replace_then_read)
    data = load_training_data(splits, include_test=False)
    expected = synthetic_transactions()["is_fraud"][: ROWS["train"]]
    np.testing.assert_array_equal(data.splits["train"].labels, expected)


@pytest.mark.parametrize("content", [None, "", "[]", "{}", '{"train": {}}'])
def test_a_broken_manifest_is_refused(splits: Path, content: str | None) -> None:
    manifest = splits / "manifest.json"
    manifest.unlink()
    if content is not None:
        manifest.write_text(content, encoding="utf-8")
    with pytest.raises(TrainingDataError, match="no valid manifest"):
        load_training_data(splits, include_test=False)


def examples(hours: list[int], labels: list[int]) -> Examples:
    rows = len(hours)
    return Examples(
        features=pd.DataFrame({"row": range(rows)}),
        labels=np.array(labels),
        amounts=np.ones(rows),
        card_ids=np.zeros(rows, dtype=np.int64),
        times=pd.Timestamp("2019-01-01") + pd.Series(pd.to_timedelta(hours, unit="h")),
    )


def test_the_latest_rows_are_held_out_with_their_ties() -> None:
    # A quarter of eight rows starts at row 6, whose time started at row 5.
    earlier, later = hold_out_latest(
        examples([0, 1, 2, 3, 4, 5, 5, 6], [0, 1, 0, 0, 0, 1, 0, 0]), 25
    )
    assert earlier.features["row"].tolist() == [0, 1, 2, 3, 4]
    assert later.features["row"].tolist() == [5, 6, 7]
    assert later.labels.tolist() == [1, 0, 0]


@pytest.mark.parametrize("labels", [[0, 0, 0, 1], [0, 1, 0, 0], [1, 1, 0, 1]])
def test_both_parts_need_both_classes(labels: list[int]) -> None:
    with pytest.raises(TrainingDataError, match="needs fraud and good rows"):
        hold_out_latest(examples([0, 1, 2, 3], labels), 50)


def test_a_file_that_is_not_parquet_ends_in_the_error_of_training(splits: Path) -> None:
    (splits / "train.parquet").write_bytes(b"not a table")
    manifest = json.loads((splits / "manifest.json").read_bytes())
    manifest["train"]["sha256"] = file_sha256(splits / "train.parquet")
    (splits / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(TrainingDataError, match=r"train\.parquet cannot be read"):
        load_training_data(splits, include_test=False)
