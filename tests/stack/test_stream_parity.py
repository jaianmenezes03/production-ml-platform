"""The whole comparison on the services of compose.yaml, with made-up cards."""

import logging
import os
import random
import signal
import subprocess
import sys
import uuid
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest
import redis
from test_feature_updates import delete, stored
from test_replay import transactions, write_split

from fraud_platform.features.history import CardHistory
from fraud_platform.features.online_store import OnlineStore, load_histories
from fraud_platform.streaming import parity as module
from fraud_platform.streaming.parity import (
    LatencySettings,
    ParityError,
    Settings,
    load_settings,
    measure_reads,
    run,
)
from fraud_platform.streaming.replay import replay

pytestmark = pytest.mark.stack

CONFIG = Path(__file__).parents[2] / "configs" / "streaming.yaml"
ROWS = 80
TRAIN_ROWS = 40


@pytest.fixture
def topic() -> Iterator[str]:
    name = f"parity-test-{uuid.uuid4()}"
    yield name
    delete(name)


@pytest.fixture
def frame() -> pd.DataFrame:
    """Three cards that nobody else has, far above the ones of the dataset."""
    rows = transactions(ROWS)
    first = random.SystemRandom().randrange(10**12, 2**61)
    rows["card_id"] += first
    rows["trans_num"] = [uuid.uuid4().hex for _ in range(ROWS)]
    return rows


@pytest.fixture
def folder(tmp_path: Path, frame: pd.DataFrame) -> Path:
    """There is no test split, so opening it would fail."""
    return write_splits(tmp_path / "splits", frame)


def write_splits(folder: Path, frame: pd.DataFrame) -> Path:
    write_split(folder, frame[:TRAIN_ROWS], "train")
    manifest = (folder / "manifest.json").read_text(encoding="utf-8")
    write_split(folder, frame[TRAIN_ROWS:], "validation")
    other = (folder / "manifest.json").read_text(encoding="utf-8")
    joined = manifest.rstrip("}") + "}, " + other.lstrip("{")
    (folder / "manifest.json").write_text(joined, encoding="utf-8")
    return folder


@pytest.fixture
def settings() -> Settings:
    latency = LatencySettings(reads=20, clients=[1, 2], limit_ms=50.0)
    return replace(load_settings(CONFIG), latency=latency)


def test_the_stream_gives_the_features_of_the_batch(
    folder: Path,
    frame: pd.DataFrame,
    settings: Settings,
    topic: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(module, "load_settings", lambda _: settings)
    monkeypatch.setattr(sys, "argv", ["parity", "--splits", str(folder), "--topic", topic])
    caplog.set_level(logging.INFO)
    module.main()
    assert "3 histories loaded" in caplog.text
    assert "40 rows, 0 missing, 0 repeated, 0 unknown. 40 exactly equal" in caplog.text
    for source in ("Feast", "Redis"):
        for clients in (1, 2):
            assert f"{source}, {clients} at once, 20 reads" in caplog.text

    # The store has gone on, so a second run must not load the histories again.
    versions = [found.version for found in stored(sorted(frame["card_id"].unique().tolist()))]
    again = run(folder, settings, topic)
    assert (again.rows, again.is_equal) == (40, True)
    assert versions == [
        found.version for found in stored(sorted(frame["card_id"].unique().tolist()))
    ]


def test_one_transaction_out_of_a_history_makes_it_fail(
    folder: Path, frame: pd.DataFrame, settings: Settings, topic: str
) -> None:
    train = frame[:TRAIN_ROWS]
    card = int(frame["card_id"].iloc[-1])
    lost = train.index[train["card_id"] == card][3]

    def load_without_one(store: OnlineStore, rows: pd.DataFrame) -> int:
        return load_histories(store, rows.drop(index=lost))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module, "load_histories", load_without_one)
        found = run(folder, settings, topic)
    rows = int((frame["card_id"][TRAIN_ROWS:] == card).sum())
    assert not found.is_equal
    assert (found.missing, found.repeated, found.unknown) == (0, 0, 0)
    # Every later row of that card, and no row of another one.
    assert found.different["card_count_30d"] == rows
    assert found.exact_rows == ROWS - TRAIN_ROWS - rows


def test_a_history_changed_after_the_last_event_is_an_error(
    folder: Path, frame: pd.DataFrame, settings: Settings, topic: str
) -> None:
    """The replay was made by hand before, which must not skip the load."""
    replay(folder, "validation", broker=settings.broker, topic=topic)
    assert run(folder, settings, topic).is_equal
    card = int(frame["card_id"].iloc[0])
    with OnlineStore(settings.store, 15.0) as store:
        kept = store.read(card)
        store.save(kept, replace(kept.history, transactions=kept.history.transactions[1:]))
    with pytest.raises(ParityError, match="1 cards"):
        run(folder, settings, topic)


# Dies without any clean-up, as when it is killed, once its updater is at work.
ORPHAN = """
import multiprocessing, os, sys, time
from pathlib import Path
from confluent_kafka.admin import AdminClient
from fraud_platform.streaming import parity as module

if __name__ == "__main__":
    settings = module.load_settings(Path(sys.argv[1]))
    child = multiprocessing.get_context("spawn").Process(
        target=module._update_until_killed, args=(settings, sys.argv[2])
    )
    child.start()
    admin = AdminClient({"bootstrap.servers": settings.broker})
    while module.features_topic(sys.argv[2]) not in admin.list_topics(timeout=15).topics:
        assert child.is_alive()
        time.sleep(0.1)
    print(child.pid, flush=True)
    os._exit(0)
"""


def test_an_updater_ends_when_its_program_was_killed(tmp_path: Path, topic: str) -> None:
    script = tmp_path / "orphan.py"
    script.write_text(ORPHAN, encoding="utf-8")
    with subprocess.Popen(
        [sys.executable, str(script), str(CONFIG), topic], stdout=subprocess.PIPE, text=True
    ) as program:
        assert program.stdout is not None
        updater = int(program.stdout.readline())
        try:
            # The updater keeps the output open while it lives, so this waits for its end.
            program.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            os.kill(updater, signal.SIGTERM)
            raise
    assert program.returncode == 0


def test_an_updater_that_stops_ends_the_comparison(
    folder: Path, frame: pd.DataFrame, settings: Settings, topic: str
) -> None:
    def load_later_rows(store: OnlineStore, _: pd.DataFrame) -> int:
        """The first event is older than what the store has, and the updater refuses it."""
        return load_histories(store, frame.drop(index=TRAIN_ROWS))

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(module, "load_histories", load_later_rows)
        with pytest.raises(ParityError, match="An updater stopped"):
            run(folder, settings, topic)


def test_waiting_for_events_that_nobody_updates_has_an_end(
    folder: Path, settings: Settings, topic: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    replay(folder, "validation", broker=settings.broker, topic=topic)
    monkeypatch.setattr(module, "STALLED_SECONDS", 2.0)
    with pytest.raises(ParityError, match="No event was confirmed"):
        module._wait_for([], settings, topic)


def test_two_sources_with_different_histories_are_not_timed(
    frame: pd.DataFrame, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    card = int(frame["card_id"].iloc[0])
    with OnlineStore(settings.store, 15.0) as store:
        load_histories(store, frame)
    monkeypatch.setattr(module, "_read_redis", lambda *_: CardHistory(card))
    with pytest.raises(ParityError, match="the same history"):
        measure_reads(settings, [card])


def test_a_card_that_redis_does_not_have_is_an_error(settings: Settings) -> None:
    unknown = random.SystemRandom().randrange(10**12, 2**61)
    with pytest.raises(ParityError, match="every card"):
        measure_reads(settings, [unknown])


def test_redis_that_is_down_is_an_error(settings: Settings) -> None:
    with pytest.raises(redis.RedisError):
        measure_reads(replace(settings, redis="redis://127.0.0.1:1"), [1])
