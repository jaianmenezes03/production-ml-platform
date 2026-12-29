"""The command that only loads the histories of the training split, with made-up cards."""

import subprocess
import sys
from collections.abc import Hashable
from functools import reduce
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import test_stream_parity
from test_feature_updates import FEAST, stored
from test_replay import write_split
from test_stream_parity import TRAIN_ROWS, write_splits

from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.online_store import OnlineStore
from fraud_platform.streaming.parity import Settings, run

pytestmark = pytest.mark.stack

ROOT = Path(__file__).parents[2]
frame = test_stream_parity.frame
settings = test_stream_parity.settings
topic = test_stream_parity.topic


def load(folder: Path) -> tuple[int, str]:
    result = subprocess.run(
        [sys.executable, "-m", "fraud_platform.streaming.histories", "--splits", str(folder)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    return result.returncode, result.stderr


def event(row: dict[Hashable, Any]) -> CardTransaction:
    time = row["trans_date_trans_time"].to_pydatetime()
    return CardTransaction(row["trans_num"], row["card_id"], time, row["amt"])


def one_by_one(rows: pd.DataFrame) -> list[CardHistory]:
    """What each card has after its transactions arrive in order, without the code of the load."""
    events = [event(row) for row in rows.to_dict("records")]
    cards = sorted({one.card_id for one in events})
    return [
        reduce(CardHistory.add, [one for one in events if one.card_id == card], CardHistory(card))
        for card in cards
    ]


def test_the_histories_are_the_ones_of_the_split_and_the_parity_goes_on_from_them(
    tmp_path: Path, frame: pd.DataFrame, settings: Settings, topic: str
) -> None:
    train = frame[:TRAIN_ROWS]
    # The others do not exist here, so opening one would fail.
    alone = write_split(tmp_path / "alone", train, "train")
    assert load(alone) == (0, "3 histories loaded, 0 already there\n")
    expected = one_by_one(train)
    first = stored([history.card_id for history in expected])
    assert [found.history for found in first] == expected

    assert load(alone) == (0, "0 histories loaded, 3 already there\n")
    assert stored([history.card_id for history in expected]) == first

    assert run(write_splits(tmp_path / "splits", frame), settings, topic).is_equal
    # Now they have later transactions.
    later = stored([history.card_id for history in expected])
    assert later != first
    assert load(alone) == (1, "3 cards already have another history in the store\n")
    assert stored([history.card_id for history in expected]) == later


def test_one_card_with_a_later_history_stops_the_others(
    tmp_path: Path, frame: pd.DataFrame
) -> None:
    train = frame[:TRAIN_ROWS]
    expected = one_by_one(train)
    # The last one, so that the others were already found missing.
    card = expected[-1].card_id
    later = [event(row) for row in frame.to_dict("records") if row["card_id"] == card][-1]
    with OnlineStore(FEAST, 15.0) as store:
        kept = store.save(store.read(card), expected[-1].add(later))
    assert load(write_split(tmp_path / "splits", train, "train"))[0] == 1
    *others, last_one = stored([history.card_id for history in expected])
    assert last_one == kept
    assert [one.version for one in others] == [0, 0]


def test_a_changed_split_never_reaches_the_store(tmp_path: Path, frame: pd.DataFrame) -> None:
    folder = write_split(tmp_path / "splits", frame[:TRAIN_ROWS], "train")
    frame[: TRAIN_ROWS - 1].to_parquet(folder / "train.parquet")
    code, error = load(folder)
    assert code == 1
    assert "does not match manifest.json" in error
    assert {one.version for one in stored(frame["card_id"].unique().tolist())} == {0}
