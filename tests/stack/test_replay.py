"""The replay. The tests marked `stack` use the broker of compose.yaml, the others need nothing."""

import json
import logging
import socket
import subprocess
import sys
import time
import uuid
from collections import defaultdict
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from committed import committed
from confluent_kafka import (
    OFFSET_INVALID,
    Consumer,
    KafkaError,
    Producer,
    TopicPartition,
    consistent,
)
from confluent_kafka.admin import AdminClient
from confluent_kafka.cimpl import NewTopic

from fraud_platform.features.schema import CATEGORIES
from fraud_platform.ingestion.download import file_sha256
from fraud_platform.ingestion.splits import SplitFileError
from fraud_platform.streaming import replay as module
from fraud_platform.streaming.events import EventError, decode, encode, events_of
from fraud_platform.streaming.replay import ReplayError, ReplayResult, default_topic, replay

BROKER = "127.0.0.1:9092"
NOTHING_LISTENS = "127.0.0.1:1"
SECONDS = 15.0
ROWS = 1000
SETTINGS = {"cleanup.policy": "delete", "retention.ms": "-1", "retention.bytes": "-1"}


def transactions(rows: int = ROWS) -> pd.DataFrame:
    """Each time is shared by two rows, which often have the same card."""
    random = np.random.default_rng(3)
    return pd.DataFrame(
        {
            "trans_num": [f"{number:032x}" for number in random.permutation(rows)],
            "trans_date_trans_time": pd.Series(
                pd.Timestamp("2020-06-21") + pd.to_timedelta(np.arange(rows) // 2, unit="min")
            ).astype("datetime64[us]"),
            "card_id": random.integers(0, 3, rows) * 5,
            "merchant": "fraud_Example Shop",
            "category": random.choice(CATEGORIES, rows),
            "amt": random.lognormal(3, 1, rows),
            "lat": random.uniform(-90, 90, rows),
            "long": random.uniform(-180, 180, rows),
            "merch_lat": random.uniform(-90, 90, rows),
            "merch_long": random.uniform(-180, 180, rows),
            "is_fraud": random.integers(0, 2, rows),
        }
    )


def write_split(folder: Path, frame: pd.DataFrame, name: str = "validation") -> Path:
    """Only this split exists, so opening another one fails."""
    folder.mkdir(exist_ok=True)
    path = folder / f"{name}.parquet"
    frame.to_parquet(path)
    manifest = {name: {"sha256": file_sha256(path)}}
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return write_split(tmp_path / "splits", transactions())


@pytest.fixture
def topic() -> Iterator[str]:
    """A name that nobody uses. The topic is deleted at the end if the test created it."""
    name = f"replay-test-{uuid.uuid4()}"
    yield name
    admin = AdminClient({"bootstrap.servers": BROKER})
    if name in admin.list_topics(timeout=SECONDS).topics:
        admin.delete_topics([name], request_timeout=SECONDS)[name].result(SECONDS)


def create(topic: str, partitions: int = 4, **changed: str) -> None:
    settings = SETTINGS | {name.replace("_", "."): value for name, value in changed.items()}
    admin = AdminClient({"bootstrap.servers": BROKER})
    new = NewTopic(topic, partitions, config=settings)
    admin.create_topics([new], request_timeout=SECONDS)[topic].result(SECONDS)


def write(topic: str, value: bytes, key: bytes = b"0", partition: int = 0) -> None:
    producer = Producer({"bootstrap.servers": BROKER})
    producer.produce(topic, value, key, partition)
    assert producer.flush(SECONDS) == 0


def stored(topic: str) -> dict[int, list[tuple[bytes | None, bytes | None]]]:
    """What a reader of committed events gets from each partition, in order."""
    found = defaultdict(list)
    for message in committed(BROKER, topic, SECONDS):
        number = message.partition()
        assert number is not None
        found[number].append((message.key(), message.value()))
    return dict(found)


def require_whole(topic: str, frame: pd.DataFrame) -> None:
    """Every row once, with its card as the key and in the order of the file for each card."""
    found = [pair for pairs in stored(topic).values() for pair in pairs]
    assert len(found) == len(frame)
    by_card = defaultdict(list)
    for key, value in found:
        assert key is not None
        by_card[int(key)].append(decode(value))
    assert dict(by_card) == {
        card: events_of(rows) for card, rows in frame.groupby("card_id", sort=False)
    }


def run(folder: Path, topic: str, broker: str = BROKER, seconds: float = SECONDS) -> ReplayResult:
    return replay(folder, "validation", broker=broker, topic=topic, seconds=seconds)


# Runs a replay that kills itself, without any clean-up, around one of its commits.
KILLED = """
import os, signal, sys
from pathlib import Path
from confluent_kafka import Producer
from fraud_platform.streaming import replay as module

folder, broker, topic, moment, commits = sys.argv[1:]

class Killed(Producer):
    done = 0
    def commit_transaction(self, timeout=-1):
        if moment == "before" and self.done == int(commits):
            assert self.flush(15) == 0
            os.kill(os.getpid(), signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
        super().commit_transaction(timeout)
        self.done += 1
        if moment == "after" and self.done == int(commits):
            os.kill(os.getpid(), signal.SIGTERM if os.name == "nt" else signal.SIGKILL)

module.Producer = Killed
module.EVENTS_PER_TRANSACTION = 150
module.replay(Path(folder), "validation", broker=broker, topic=topic, seconds=15.0)
raise SystemExit("it was not killed")
"""


def run_and_kill(folder: Path, topic: str, moment: str, commits: int) -> None:
    command = [sys.executable, "-c", KILLED, str(folder), BROKER, topic, moment, str(commits)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=90, check=False)
    assert result.returncode not in (0, 1), result.stderr


# Without a broker


class EarlyEnd:
    """A broker that says once that the partition ended, before its last two events."""

    def __init__(self, _: object) -> None:
        self.said = [[(b"a", None, 0), (None, KafkaError._PARTITION_EOF, 1)]]
        self.said += [[(b"b", None, 1), (b"c", None, 2)], [(None, KafkaError._PARTITION_EOF, 4)]]

    def list_topics(self, topic: str, timeout: float) -> SimpleNamespace:
        return SimpleNamespace(topics={topic: SimpleNamespace(partitions={0: None})})

    def get_watermark_offsets(self, *_: object) -> tuple[int, int]:
        # Three events and the marker of their transaction.
        return 0, 4

    def assign(self, _: object) -> None:
        pass

    def consume(self, *_: object) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(
                value=partial(bytes, value or b""),
                error=partial(lambda one: one and SimpleNamespace(code=lambda: one), error),
                partition=lambda: 0,
                offset=partial(int, offset),
            )
            for value, error, offset in self.said.pop(0)
        ]

    def close(self) -> None:
        pass


def test_the_tests_read_past_an_end_that_came_too_early(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys.modules["committed"], "Consumer", EarlyEnd)
    found = committed("unused", "unused", SECONDS)
    assert [message.offset() for message in found] == [0, 1, 2]


@pytest.mark.parametrize("split", ["test", "", "../validation", "Test"])
def test_another_split_is_refused_before_any_file_or_the_broker(tmp_path: Path, split: str) -> None:
    # An open file would give SplitFileError, and the broker would take its time to fail.
    with pytest.raises(ReplayError, match="Only train and validation"):
        replay(tmp_path / "missing", split, broker=NOTHING_LISTENS, topic="unused")


def test_the_command_refuses_the_test_split(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(sys, "argv", ["replay", "test", "--splits", str(tmp_path)])
    with pytest.raises(SystemExit) as stopped:
        module.main()
    assert stopped.value.code == 1
    assert "Only train and validation can be replayed" in caplog.text


def test_a_changed_file_is_refused_before_the_broker(folder: Path) -> None:
    # Valid rows, so only the checksum in the manifest can tell that they are not the ones written.
    transactions(10).to_parquet(folder / "validation.parquet")
    with pytest.raises(SplitFileError, match="does not match"):
        run(folder, "unused", NOTHING_LISTENS)


def test_rows_out_of_order_or_repeated_are_refused(tmp_path: Path) -> None:
    frame = transactions(10)
    write_split(tmp_path / "a", frame.iloc[::-1])
    with pytest.raises(ReplayError, match="not in order of time"):
        run(tmp_path / "a", "unused", NOTHING_LISTENS)
    write_split(tmp_path / "b", frame.assign(trans_num=["a", "b", *"cdefgh", "i", "a"]))
    with pytest.raises(ReplayError, match="repeated transaction"):
        run(tmp_path / "b", "unused", NOTHING_LISTENS)


def test_a_wrong_value_in_the_last_row_stops_it_before_the_broker(tmp_path: Path) -> None:
    frame = transactions(10)
    frame.loc[9, "amt"] = np.nan
    with pytest.raises(EventError, match="amount"):
        run(write_split(tmp_path / "splits", frame), "unused", NOTHING_LISTENS)


@pytest.mark.parametrize("seconds", [0, 0.0001, -1.0, float("nan"), 60.5, float("inf")])
def test_a_call_always_has_a_time_limit(folder: Path, seconds: float) -> None:
    with pytest.raises(ValueError, match="time limit"):
        run(folder, "unused", NOTHING_LISTENS, seconds)


def test_a_broker_that_is_down_gives_an_error_in_time(
    folder: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    options = ["--splits", str(folder), "--broker", NOTHING_LISTENS]
    monkeypatch.setattr(sys, "argv", ["replay", "validation", *options])
    monkeypatch.setattr(module, "SECONDS", 1.0)
    caplog.set_level(logging.INFO)
    start = time.monotonic()
    with pytest.raises(SystemExit) as stopped:
        module.main()
    assert time.monotonic() - start < 10
    assert stopped.value.code == 1
    assert f"The broker at {NOTHING_LISTENS}" in caplog.text
    assert "sent" not in caplog.text


def test_a_broker_that_never_answers_gives_an_error_in_time(folder: Path) -> None:
    with socket.create_server(("127.0.0.1", 0)) as silent:
        start = time.monotonic()
        with pytest.raises(ReplayError, match="The broker at"):
            run(folder, "unused", f"127.0.0.1:{silent.getsockname()[1]}", 1.0)
        assert time.monotonic() - start < 10


def test_each_split_has_its_own_topic() -> None:
    assert default_topic("validation") == "transactions-validation"
    assert default_topic("train") == "transactions-train"


# With the broker


@pytest.mark.stack
@pytest.mark.parametrize("split", ["train", "validation"])
def test_the_topic_gets_the_whole_file(
    tmp_path: Path,
    topic: str,
    split: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    folder = write_split(tmp_path / "splits", transactions(), split)
    options = ["--splits", str(folder), "--broker", BROKER, "--topic", topic]
    monkeypatch.setattr(sys, "argv", ["replay", split, *options])
    monkeypatch.setattr(module, "EVENTS_PER_TRANSACTION", 300)
    caplog.set_level(logging.INFO)
    module.main()
    assert [record.getMessage() for record in caplog.records if record.name == module.__name__] == [
        "300 of 1000",
        "600 of 1000",
        "900 of 1000",
        "1000 of 1000",
        f"{topic}: 0 already there, 1000 sent",
    ]
    require_whole(topic, transactions())


@pytest.mark.stack
def test_the_topic_keeps_everything_and_follows_the_rule_of_the_key(
    folder: Path, topic: str
) -> None:
    run(folder, topic)
    # A new topic has to be equal to one created by hand with these settings.
    other = f"{topic}-other"
    create(other)
    try:
        assert run(folder, other).sent == ROWS
    finally:
        admin = AdminClient({"bootstrap.servers": BROKER})
        admin.delete_topics([other], request_timeout=SECONDS)[other].result(SECONDS)
    for number, pairs in stored(topic).items():
        assert {consistent(key or b"", 4) for key, _ in pairs} == {number}


@pytest.mark.stack
def test_running_again_adds_nothing(folder: Path, topic: str) -> None:
    assert run(folder, topic) == ReplayResult(already_there=0, sent=ROWS)
    before = stored(topic)
    assert run(folder, topic) == ReplayResult(already_there=ROWS, sent=0)
    assert stored(topic) == before


@pytest.mark.stack
def test_a_replay_killed_twice_ends_with_every_event_once(folder: Path, topic: str) -> None:
    # Events of the open transaction are in the broker, but were never committed.
    run_and_kill(folder, topic, "before", 2)
    # The second one is killed as soon as a commit returns.
    run_and_kill(folder, topic, "after", 1)
    assert run(folder, topic) == ReplayResult(already_there=450, sent=550)
    require_whole(topic, transactions())


@pytest.mark.stack
def test_the_older_of_two_replays_is_stopped(
    folder: Path, topic: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "EVENTS_PER_TRANSACTION", 200)
    second: list[ReplayResult] = []

    class Overtaken(Producer):
        """Before its second commit, another replay of the same topic runs to the end."""

        commits = 0

        def commit_transaction(self, timeout: float = -1) -> None:
            self.commits += 1
            if self.commits == 2 and not second:
                assert self.flush(SECONDS) == 0
                monkeypatch.setattr(module, "Producer", Producer)
                second.append(run(folder, topic))
            super().commit_transaction(timeout)

    monkeypatch.setattr(module, "Producer", Overtaken)
    with pytest.raises(ReplayError, match="fenced"):
        run(folder, topic)
    assert second == [ReplayResult(already_there=200, sent=800)]
    require_whole(topic, transactions())


@pytest.mark.stack
@pytest.mark.parametrize(
    "change",
    ["amount", "order", "shorter", "other ids"],
)
def test_a_topic_filled_from_another_file_is_refused(
    tmp_path: Path, topic: str, change: str
) -> None:
    frame = transactions()
    run(write_split(tmp_path / "first", frame), topic)
    before = stored(topic)
    if change == "amount":
        frame["amt"] = [*frame["amt"][:-1], 1.25]
    elif change == "order":
        # The same transactions, with two of one card and one time in the other order.
        same = frame.duplicated(["trans_date_trans_time", "card_id"])
        later = int(same.to_numpy().argmax())
        order = list(range(ROWS))
        order[later - 1], order[later] = later, later - 1
        frame = frame.iloc[order]
    elif change == "shorter":
        frame = frame.head(ROWS - 1)
    else:
        frame["trans_num"] = [f"{number:032x}" for number in range(ROWS, 2 * ROWS)]
    with pytest.raises(ReplayError, match="content that this file does not put there"):
        run(write_split(tmp_path / "second", frame), topic)
    assert stored(topic) == before


@pytest.mark.stack
def test_a_topic_that_lost_its_first_events_is_refused(folder: Path, topic: str) -> None:
    run(folder, topic)
    before = stored(topic)
    admin = AdminClient({"bootstrap.servers": BROKER})
    # The first offset that stays.
    places = [TopicPartition(topic, number, 5) for number in before]
    for future in admin.delete_records(places, request_timeout=SECONDS).values():
        future.result(SECONDS)
    with pytest.raises(ReplayError, match="The broker at"):
        run(folder, topic)


@pytest.mark.stack
def test_reading_the_topic_saves_no_place_in_it(folder: Path, topic: str) -> None:
    run(folder, topic)
    run(folder, topic)
    consumer = Consumer({"bootstrap.servers": BROKER, "group.id": f"reader-{topic}"})
    try:
        places = consumer.committed([TopicPartition(topic, n) for n in range(4)], SECONDS)
    finally:
        consumer.close()
    assert [place.offset for place in places] == [OFFSET_INVALID] * 4


@pytest.mark.stack
def test_the_same_event_under_another_key_is_refused(folder: Path, topic: str) -> None:
    create(topic)
    first = events_of(transactions())[0]
    partition = consistent(str(first.card_id).encode(), 4)
    write(topic, encode(first), b"other", partition)
    with pytest.raises(ReplayError, match="content that this file does not put there"):
        run(folder, topic)


@pytest.mark.stack
@pytest.mark.parametrize(
    ("partitions", "changed"),
    [
        (3, {}),
        (5, {}),
        (4, {"cleanup_policy": "compact"}),
        (4, {"retention_ms": "604800000"}),
        (4, {"retention_bytes": "1000000"}),
    ],
)
def test_a_topic_with_other_settings_is_refused(
    folder: Path, topic: str, partitions: int, changed: dict[str, str]
) -> None:
    create(topic, partitions, **changed)
    with pytest.raises(ReplayError, match="exists with other settings"):
        run(folder, topic)
    assert stored(topic) == {}


@pytest.mark.stack
@pytest.mark.parametrize("name", ["not a name", ""])
def test_a_name_that_is_not_valid_gives_an_error(folder: Path, name: str) -> None:
    with pytest.raises(ReplayError, match="The broker at"):
        run(folder, name)


@pytest.mark.stack
def test_an_event_that_is_not_delivered_stops_the_replay(folder: Path, topic: str) -> None:
    create(topic, max_message_bytes="100")
    with pytest.raises(ReplayError, match="too large"):
        run(folder, topic)
    # The replay left its transaction open, and nobody can read past it. The next one ends it.
    settings = {"bootstrap.servers": BROKER, "transactional.id": f"replay-{topic}"}
    Producer(settings).init_transactions(SECONDS)
    assert stored(topic) == {}


@pytest.mark.stack
def test_a_transaction_that_another_program_left_open_is_not_ignored(
    folder: Path, topic: str
) -> None:
    create(topic)
    other = Producer({"bootstrap.servers": BROKER, "transactional.id": f"other-{topic}"})
    other.init_transactions(SECONDS)
    other.begin_transaction()
    other.produce(topic, b"hidden", b"0", 0)
    assert other.flush(SECONDS) == 0
    with pytest.raises(ReplayError, match="could not be read to the end"):
        run(folder, topic, seconds=5.0)
    other.abort_transaction(SECONDS)
    assert run(folder, topic).sent == ROWS
    require_whole(topic, transactions())
