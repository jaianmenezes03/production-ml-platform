"""The updater on the broker and the Feast server of compose.yaml."""

import json
import os
import random
import subprocess
import sys
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
import pytest
import redis
from confluent_kafka import Consumer, KafkaError, Producer, TopicPartition
from confluent_kafka.admin import AdminClient

from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.features.online_store import OnlineStore, OnlineStoreError, StoredHistory
from fraud_platform.features.schema import CATEGORIES
from fraud_platform.streaming import updater as module
from fraud_platform.streaming.events import encode, events_of
from fraud_platform.streaming.topics import PARTITIONS, place_of, prepare_topic
from fraud_platform.streaming.updater import UpdateError, Updater

pytestmark = pytest.mark.stack

BROKER = "127.0.0.1:9092"
FEAST = "http://127.0.0.1:6566"
REDIS = "redis://127.0.0.1:6379"
SECONDS = 15.0
ROWS = 30
KILLED_AT = 11
STEPS = ("offset", "read", "publish", "save", "commit")


# One for all, because its calls fail if it is thrown away before they end.
ADMIN = AdminClient({"bootstrap.servers": BROKER})


def new_topic() -> str:
    return f"updater-test-{uuid.uuid4()}"


def delete(topic: str) -> None:
    names = [name for name in ADMIN.list_topics(timeout=SECONDS).topics if topic in name]
    for future in ADMIN.delete_topics(names, request_timeout=SECONDS).values():
        future.result(SECONDS)


@pytest.fixture
def topic() -> Iterator[str]:
    name = new_topic()
    yield name
    delete(name)


def cards(count: int, same_partition: bool = False) -> list[int]:
    """Far above the cards of the dataset. Nobody else has them, so nothing has to be deleted."""
    found: list[int] = []
    while len(found) < count:
        card = random.SystemRandom().randrange(10**12, 2**62)
        if not same_partition or place_of(card)[1] == 0:
            found.append(card)
    return found


def transactions(owners: Sequence[int], rows: int = ROWS) -> pd.DataFrame:
    """Under 30 days in all, so a history keeps every row. Many rows share card and time."""
    chance = np.random.default_rng(5)
    return pd.DataFrame(
        {
            "trans_num": [uuid.uuid4().hex for _ in range(rows)],
            "trans_date_trans_time": pd.Series(
                pd.Timestamp("2020-06-21") + pd.to_timedelta(np.arange(rows) // 3 * 3, unit="h")
            ).astype("datetime64[us]"),
            "card_id": pd.Series([owners[n % len(owners)] for n in chance.permutation(rows)]),
            "category": chance.choice(CATEGORIES, rows),
            "amt": chance.lognormal(3, 1, rows),
            "lat": chance.uniform(-90, 90, rows),
            "long": chance.uniform(-180, 180, rows),
            "merch_lat": chance.uniform(-90, 90, rows),
            "merch_long": chance.uniform(-180, 180, rows),
        }
    )


def send(topic: str, frame: pd.DataFrame) -> None:
    prepare_topic(ADMIN, topic, SECONDS)
    producer = Producer({"bootstrap.servers": BROKER})
    for event in events_of(frame):
        key, partition = place_of(event.card_id)
        producer.produce(topic, encode(event), key, partition)
    assert producer.flush(SECONDS) == 0


def published(topic: str) -> list[dict[str, Any]]:
    """The features that a reader of committed events gets, in order inside each card."""
    consumer = Consumer(
        {
            "bootstrap.servers": BROKER,
            "group.id": f"test-{uuid.uuid4()}",
            "enable.auto.commit": False,
            "isolation.level": "read_committed",
            "enable.partition.eof": True,
        }
    )
    name = f"{topic}-features"
    found = []
    ended: set[int | None] = set()
    try:
        consumer.assign([TopicPartition(name, number, 0) for number in range(PARTITIONS)])
        deadline = time.monotonic() + SECONDS
        while len(ended) < PARTITIONS:
            assert time.monotonic() < deadline
            message = consumer.poll(0.1)
            if message is None:
                continue
            error = message.error()
            if error is not None:
                assert error.code() == KafkaError._PARTITION_EOF
                ended.add(message.partition())
                continue
            row = json.loads(message.value() or b"")
            assert (message.key(), message.partition()) == place_of(row["card_id"])
            found.append(row)
    finally:
        consumer.close()
    return found


def by_card(rows: Sequence[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    found = defaultdict(list)
    for row in rows:
        found[row["card_id"]].append(row)
    return dict(found)


def expected_features(frame: pd.DataFrame) -> list[dict[str, Any]]:
    """What the batch gives for each row, with a missing value as null."""
    rows = pd.concat([frame[["trans_num", "card_id"]], build_model_inputs(frame)], axis="columns")
    return [
        {str(name): None if pd.isna(value) else value for name, value in row.items()}
        for row in rows.to_dict("records")
    ]


def stored(owners: Sequence[int]) -> list[StoredHistory]:
    with OnlineStore(FEAST, SECONDS) as store:
        return store.read_many(owners)


def require_whole(topic: str, frame: pd.DataFrame) -> None:
    """The features of each row once and in order, and every row once in the history of its card."""
    assert by_card(published(topic)) == by_card(expected_features(frame))
    owners = [int(card) for card in frame["card_id"].unique()]
    for found, owner in zip(stored(owners), owners, strict=True):
        rows = frame[frame["card_id"] == owner]
        assert found.history == CardHistory(
            owner,
            tuple(
                CardTransaction(name, owner, at.to_pydatetime(), amount)
                for name, at, amount in zip(
                    rows["trans_num"], rows["trans_date_trans_time"], rows["amt"], strict=True
                )
            ),
        )
        # A repeated event is not written again.
        assert found.version == len(rows)


def committed_offsets(topic: str) -> int:
    """How many events the group confirmed, in all partitions."""
    consumer = Consumer(
        {
            "bootstrap.servers": BROKER,
            "group.id": f"{topic}-updater",
            # The other level would wait while an updater has a transaction open.
            "isolation.level": "read_uncommitted",
        }
    )
    try:
        places = [TopicPartition(topic, number) for number in range(PARTITIONS)]
        return sum(max(0, place.offset) for place in consumer.committed(places, SECONDS))
    finally:
        consumer.close()


def finish(topic: str, rows: int, seconds: float = 60) -> None:
    """Run a new updater until the group has confirmed every event."""
    with Updater(topic, broker=BROKER, store=FEAST) as updater:
        deadline = time.monotonic() + seconds
        while updater.update_next(0.5) or committed_offsets(topic) < rows:
            assert time.monotonic() < deadline


def test_each_event_gives_the_features_of_the_batch(topic: str) -> None:
    frame = transactions(cards(4))
    send(topic, frame)
    finish(topic, ROWS)
    require_whole(topic, frame)


def test_an_event_that_was_not_committed_is_never_used(topic: str) -> None:
    owners = cards(1)
    frame = transactions(owners)
    prepare_topic(ADMIN, topic, SECONDS)
    # What a replay that was killed leaves in the topic.
    producer = Producer({"bootstrap.servers": BROKER, "transactional.id": topic})
    producer.init_transactions(SECONDS)
    key, partition = place_of(owners[0])
    for rows, is_kept in ((frame.head(5), False), (frame, True)):
        producer.begin_transaction()
        for event in events_of(rows):
            producer.produce(topic, encode(event), key, partition)
        assert producer.flush(SECONDS) == 0
        if is_kept:
            producer.commit_transaction(SECONDS)
        else:
            producer.abort_transaction(SECONDS)
    # Offsets count the markers of the transactions too.
    finish(topic, ROWS + 6)
    require_whole(topic, frame)


# An updater that kills itself, without any clean-up, right after one step of an event.
KILLED = """
import os, signal, sys
from confluent_kafka import Producer
from fraud_platform.features.online_store import OnlineStore
from fraud_platform.streaming import updater as module

topic, broker, store, step, number = sys.argv[1:]
done = 0

def after(name, result):
    global done
    if name == step:
        done += 1
        if done == int(number):
            os.kill(os.getpid(), signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
    return result

class KilledProducer(Producer):
    def send_offsets_to_transaction(self, *values):
        return after("offset", super().send_offsets_to_transaction(*values))
    def flush(self, *values):
        return after("publish", super().flush(*values))
    def commit_transaction(self, *values):
        return after("commit", super().commit_transaction(*values))

class KilledStore(OnlineStore):
    def read(self, *values):
        return after("read", super().read(*values))
    def save(self, *values):
        return after("save", super().save(*values))

module.Producer = KilledProducer
module.OnlineStore = KilledStore
module.TRANSACTION_SECONDS, module.SAVE_SECONDS = 10, 5.0
with module.Updater(topic, broker=broker, store=store) as updater:
    while True:
        updater.update_next(1.0)
"""


@dataclass
class Killed:
    frame: pd.DataFrame
    topic: str = field(default_factory=new_topic)
    saved: int = 0
    seen: int = 0


def kill_and_finish(step: str) -> Killed:
    result = Killed(transactions(cards(3)))
    send(result.topic, result.frame)
    command = [sys.executable, "-c", KILLED, result.topic, BROKER, FEAST, step, str(KILLED_AT)]
    ended = subprocess.run(command, capture_output=True, text=True, timeout=90, check=False)
    assert ended.returncode not in (0, 1), ended.stderr
    owners = [int(card) for card in result.frame["card_id"].unique()]
    result.saved = sum(len(found.history.transactions) for found in stored(owners))
    result.seen = len(published(result.topic)) if step == "commit" else -1
    finish(result.topic, ROWS)
    return result


@pytest.fixture(scope="module")
def killed() -> Iterator[dict[str, Future[Killed]]]:
    """All at the same time, because most of each one is waiting for the broker."""
    with ThreadPoolExecutor(len(STEPS)) as pool:
        runs = {step: pool.submit(kill_and_finish, step) for step in STEPS}
        yield runs
    for run in runs.values():
        if run.exception() is None:
            delete(run.result().topic)


@pytest.mark.parametrize("step", STEPS)
def test_a_process_killed_after_any_step_changes_nothing(
    killed: dict[str, Future[Killed]], step: str
) -> None:
    result = killed[step].result(120)
    # Shows that it died where it was meant to.
    assert result.saved == (KILLED_AT if step in ("save", "commit") else KILLED_AT - 1)
    if step == "commit":
        assert result.seen == KILLED_AT
    require_whole(result.topic, result.frame)


Calls = list[tuple[str, str, float]]


def recording_store(
    owner: str, calls: Calls, before_save: Callable[[StoredHistory], None] = lambda _: None
) -> type[OnlineStore]:
    class Recording(OnlineStore):
        def read(self, card_id: int) -> StoredHistory:
            calls.append((owner, "read", time.monotonic()))
            return super().read(card_id)

        def save(self, previous: StoredHistory, history: CardHistory) -> StoredHistory:
            before_save(previous)
            saved = super().save(previous, history)
            calls.append((owner, "saved", time.monotonic()))
            return saved

    return Recording


def run_until(updater: Updater, stop: threading.Event) -> None:
    with updater:
        while not stop.is_set():
            updater.update_next(0.2)


def test_the_next_owner_waits_while_a_removed_one_can_still_write(
    topic: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first one is removed from the group in the middle of a save, and the save goes on."""
    frame = transactions(cards(1, same_partition=True))
    send(topic, frame)
    calls: Calls = []
    in_save = threading.Event()
    delay = 9.0

    def stall(previous: StoredHistory) -> None:
        if previous.version == 4 and not in_save.is_set():
            in_save.set()
            time.sleep(delay)

    monkeypatch.setattr(module, "TRANSACTION_SECONDS", 14)
    monkeypatch.setattr(module, "OnlineStore", recording_store("first", calls, stall))
    # It loses its partitions after this long inside one event.
    monkeypatch.setattr(module, "SESSION_SECONDS", 6)
    monkeypatch.setattr(module, "POLL_SECONDS", 6)
    first = Updater(topic, broker=BROKER, store=FEAST)
    monkeypatch.setattr(module, "POLL_SECONDS", 120)
    monkeypatch.setattr(module, "OnlineStore", recording_store("second", calls))
    assigned: list[float] = []

    class Second(Updater):
        def _start_from_committed(self, consumer: Consumer, places: list[TopicPartition]) -> None:
            assigned.append(time.monotonic())
            super()._start_from_committed(consumer, places)

    stop = threading.Event()
    with ThreadPoolExecutor(2) as pool:
        try:
            old = pool.submit(run_until, first, stop)
            assert in_save.wait(30)
            new = pool.submit(run_until, Second(topic, broker=BROKER, store=FEAST), stop)
            with pytest.raises(UpdateError, match="The broker at"):
                old.result(60)
            deadline = time.monotonic() + 60
            while committed_offsets(topic) < ROWS and not new.done():
                assert time.monotonic() < deadline
        finally:
            stop.set()
        new.result(30)

    last_save_of_first = max(at for owner, _, at in calls if owner == "first")
    first_call_of_second = min(at for owner, _, at in calls if owner == "second")
    # It had the partition while the first one was still writing, and touched no card.
    assert assigned[0] < last_save_of_first < first_call_of_second
    require_whole(topic, frame)


# Stops with an event in its hands until it gets a line, and says every use of the store.
STOPPED = """
import sys
from confluent_kafka import Producer
from fraud_platform.features.online_store import OnlineStore
from fraud_platform.streaming import updater as module

class Stopped(Producer):
    def begin_transaction(self):
        print("has an event", flush=True)
        sys.stdin.readline()
        super().begin_transaction()

class Loud(OnlineStore):
    def _call(self, *values):
        print("used the store", flush=True)
        return super()._call(*values)

module.Producer = Stopped
module.OnlineStore = Loud
module.SESSION_SECONDS = module.POLL_SECONDS = 6
sys.argv[0] = "updater"
module.main()
"""


def test_an_updater_that_lost_the_partition_never_reaches_the_store(topic: str) -> None:
    """It wakes up when another one has done everything. It also has to end, and not hang."""
    frame = transactions(cards(1, same_partition=True))
    send(topic, frame)
    with subprocess.Popen(
        [sys.executable, "-c", STOPPED, topic],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        # Reading a line has no limit of its own.
        limit = threading.Timer(60, process.kill)
        limit.start()
        try:
            assert process.stdout is not None
            assert process.stdout.readline() == "has an event\n"
            limit.cancel()
            finish(topic, ROWS)
            said, errors = process.communicate("\n", timeout=30)
        finally:
            limit.cancel()
            process.kill()
    assert said == ""
    assert process.returncode == 1
    assert "The broker at 127.0.0.1:9092 failed" in errors
    require_whole(topic, frame)


def test_partitions_change_hands_while_both_work(
    topic: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    frame = transactions(cards(12), rows=600)
    calls: Calls = []
    joined = threading.Event()

    class Second(Updater):
        def _start_from_committed(self, consumer: Consumer, places: list[TopicPartition]) -> None:
            super()._start_from_committed(consumer, places)
            joined.set()

    stops = [threading.Event(), threading.Event()]
    with ThreadPoolExecutor(2) as pool:
        try:
            send(topic, frame[:300])
            monkeypatch.setattr(module, "OnlineStore", recording_store("first", calls))
            first = pool.submit(run_until, Updater(topic, broker=BROKER, store=FEAST), stops[0])
            # The second one takes partitions while the first one still has events to do.
            monkeypatch.setattr(module, "OnlineStore", recording_store("second", calls))
            second = pool.submit(run_until, Second(topic, broker=BROKER, store=FEAST), stops[1])
            assert joined.wait(60)
            # The first one leaves in the middle of these, and the second one takes the rest.
            send(topic, frame[300:])
            stops[0].set()
            first.result(30)
            assert committed_offsets(topic) < len(frame)
            deadline = time.monotonic() + 60
            while committed_offsets(topic) < len(frame):
                assert time.monotonic() < deadline
                assert not second.done()
        finally:
            for stop in stops:
                stop.set()
        second.result(30)
    assert {owner for owner, _, _ in calls} == {"first", "second"}
    require_whole(topic, frame)


def test_an_event_out_of_order_changes_nothing(topic: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "TRANSACTION_SECONDS", 10)
    monkeypatch.setattr(module, "SAVE_SECONDS", 5.0)
    frame = transactions(cards(1, same_partition=True))
    in_order = frame.drop(index=5)
    # An event of 15 hours comes after one of 87 hours.
    send(topic, pd.concat([in_order, frame.loc[[5]]]))
    # Starting again does not get past it either.
    for _ in range(2):
        with pytest.raises(UpdateError, match="does not fit the history"):
            finish(topic, ROWS)
        assert committed_offsets(topic) == ROWS - 1
    require_whole(topic, in_order)


def update(updater: Updater, events: int) -> None:
    deadline = time.monotonic() + 60
    while events:
        assert time.monotonic() < deadline
        events -= updater.update_next(0.5)


def test_a_late_write_is_dropped_by_feast(topic: str) -> None:
    """The usual case. The write reaches Feast after newer ones, and Feast compares it."""
    owners = cards(1, same_partition=True)
    frame = transactions(owners)
    send(topic, frame)
    with Updater(topic, broker=BROKER, store=FEAST) as updater, OnlineStore(FEAST, SECONDS) as late:
        update(updater, 10)
        held = stored(owners)
        update(updater, 10)
        with pytest.raises(OnlineStoreError, match="not kept"):
            late.write_many(held)
        update(updater, 10)
    require_whole(topic, frame)


def redis_key(client: redis.Redis, card: int) -> bytes:
    start = f'{{"card_id":{card},'.encode()
    found = [
        key
        for key in client.scan_iter(count=1000, _type="hash")
        if any(start in value for value in client.hvals(key))
    ]
    assert len(found) == 1
    return bytes(found[0])


def test_a_late_write_that_feast_had_already_compared_stops_the_updater(topic: str) -> None:
    """The rare case. Feast compares and writes in two steps, and here the second one is late.

    Nothing can drop it, so the updater has to notice, and never publish features from it.
    """
    owners = cards(1, same_partition=True)
    frame = transactions(owners)
    send(topic, frame)
    with (
        Updater(topic, broker=BROKER, store=FEAST) as updater,
        redis.Redis.from_url(REDIS, socket_timeout=SECONDS) as client,
    ):
        update(updater, 10)
        key = redis_key(client, owners[0])
        held = client.hgetall(key)
        update(updater, 10)
        client.hset(key, mapping=held)
        assert stored(owners)[0].version == 10
        with pytest.raises(UpdateError, match="lost a history"):
            update(updater, 1)
    assert committed_offsets(topic) == 20
    assert published(topic) == expected_features(frame)[:20]


def test_events_that_were_deleted_are_an_error(topic: str) -> None:
    owners = cards(1, same_partition=True)
    send(topic, transactions(owners))
    place = TopicPartition(topic, 0, 5)
    for future in ADMIN.delete_records([place], request_timeout=SECONDS).values():
        future.result(SECONDS)
    with pytest.raises(UpdateError, match="The broker at"):
        finish(topic, ROWS)
    assert stored(owners)[0].version == 0


def test_the_command_updates_until_it_is_stopped(topic: str) -> None:
    frame = transactions(cards(2))
    send(topic, frame)
    command = [sys.executable, "-m", "fraud_platform.streaming.updater", topic]
    environment = os.environ | {"PYTHONUNBUFFERED": "1"}
    with subprocess.Popen(command, env=environment) as process:
        try:
            deadline = time.monotonic() + 60
            while committed_offsets(topic) < ROWS:
                assert time.monotonic() < deadline
                assert process.poll() is None
        finally:
            process.kill()
    require_whole(topic, frame)
