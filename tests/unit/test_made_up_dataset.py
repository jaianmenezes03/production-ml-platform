"""The made-up rows fit the commands and the numbers of docs/journey.md."""

import json
from pathlib import Path

import pandas as pd
import pytest

from fraud_platform.ingestion.split import write_splits
from journey import SAYS
from made_up_dataset import write_dataset

REPOSITORY = Path(__file__).parents[2]


def test_the_training_split_has_the_cards_of_the_page(tmp_path: Path) -> None:
    write_dataset(tmp_path / "raw")
    report = write_splits(tmp_path / "raw", tmp_path / "splits")
    train = pd.read_parquet(tmp_path / "splits" / "train.parquet")
    histories = SAYS["uv run python -m fraud_platform.streaming.histories"]
    assert histories == f"{train['card_id'].nunique()} histories loaded"
    page = (REPOSITORY / "docs/journey.md").read_text(encoding="utf-8")
    request = json.loads(page.partition("<<'JSON'\n")[2].partition("\nJSON\n")[0])
    # The API refuses a transaction older than the history of its card.
    last = train.loc[train["card_id"] == request["card_id"], "trans_date_trans_time"].max()
    assert last < pd.Timestamp(request["time"])
    assert report.test.frauds > 0


def test_the_rows_are_always_the_same(tmp_path: Path) -> None:
    for name in ("one", "other"):
        write_dataset(tmp_path / name)
    for path in (tmp_path / "one").iterdir():
        assert path.read_bytes() == (tmp_path / "other" / path.name).read_bytes()


@pytest.mark.parametrize("name", ["fraudTrain.csv", "fraudTest.csv"])
def test_a_dataset_is_never_replaced(tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_text("real", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_dataset(tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == [name]
    assert (tmp_path / name).read_text(encoding="utf-8") == "real"
