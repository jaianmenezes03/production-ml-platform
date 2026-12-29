"""The order of the steps of the updater, and what it does when one of them fails."""

import json
import logging
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd
import pytest
from confluent_kafka import KafkaError, KafkaException, TopicPartition

from fraud_platform.events.transactions import Delivery
from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.features.online_store import OnlineStoreError, StoredHistory
from fraud_platform.streaming import updater as module
from fraud_platform.streaming.events import COLUMNS, TransactionEvent, decode, encode
from fraud_platform.streaming.topics import TopicError, place_of
from fraud_platform.streaming.updater import UpdateError, Updater, encode_features

pytestmark = pytest.mark.filterwarnings("error")

NOW = datetime(2020, 6, 21, 12, 14, 25)
EVENT = TransactionEvent("new", 7, NOW, 20.5, "travel", 10.0, 20.0, 10.0, 20.0)
EARLIER = CardTransaction("old", 7, NOW - timedelta(hours=2), 4.5)
MARKER = "secretvalue"


@dataclass
class FakeMessage:
    content: bytes | None
    place: tuple[bytes, int] = place_of(7)
    problem: KafkaError | None = None

    def error(self) -> KafkaError | None:
        return self.problem

    def value(self) -> bytes | None:
        return self.content

    def key(self) -> bytes:
        return self.place[0]

    def partition(self) -> int:
        return self.place[1]

    def offset(self) -> int:
        return 41


@dataclass
class World:
    """Everything outside of the updater. Each step is a line in `steps`."""

    steps: list[str] = field(default_factory=list)
    messages: list[FakeMessage] = field(default_factory=list)
    kept: StoredHistory = field(
        default_factory=lambda: StoredHistory(CardHistory(7, (EARLIER,)), version=1)
    )
    # What goes wrong at each step, one for each time.
    problems: dict[str, list[Exception | None]] = field(default_factory=dict)
    published: list[tuple[Any, ...]] = field(default_factory=list)
    not_delivered: KafkaError | None = None
    not_flushed: int = 0
    clock: float = 1000.0
    settings: list[dict[str, Any]] = field(default_factory=list)
    committed: list[Any] = field(default_factory=list)
    assigned: list[TopicPartition] = field(default_factory=list)
    subscribed: dict[str, Any] = field(default_factory=dict)

    def step(self, name: str) -> None:
        self.steps.append(name)
        waiting = self.problems.get(name)
        problem = waiting.pop(0) if waiting else None
        if problem is not None:
            raise problem

    # The updater sees this object in place of the `time` module.
    def monotonic(self) -> float:
        return self.clock

    def sleep(self, seconds: float) -> None:
        self.steps.append("wait")
        self.clock += seconds


class FakeProducer:
    def __init__(self, world: World, settings: dict[str, Any]) -> None:
        self.world = world
        world.settings.append(settings)

    def init_transactions(self, _: float) -> None:
        self.world.step("init")

    def begin_transaction(self) -> None:
        self.world.step("begin")

    def send_offsets_to_transaction(
        self, places: list[TopicPartition], group: object, _: float
    ) -> None:
        assert group == "the group"
        assert [(p.topic, p.partition, p.offset) for p in places] == [("t", place_of(7)[1], 42)]
        self.world.step("offset")

    def produce(self, *values: object, on_delivery: Callable[..., None]) -> None:
        self.world.step("publish")
        self.world.published.append(values)
        self.on_delivery = on_delivery

    def flush(self, _: float) -> int:
        self.world.step("flush")
        self.on_delivery(self.world.not_delivered, None)
        return self.world.not_flushed

    def commit_transaction(self, _: float) -> None:
        self.world.step("commit")


class FakeConsumer:
    def __init__(self, world: World, settings: dict[str, Any]) -> None:
        self.world = world
        world.settings.append(settings)

    def subscribe(self, topics: list[str], **handlers: object) -> None:
        self.world.subscribed = {"topics": topics, **handlers}

    def poll(self, _: float) -> FakeMessage | None:
        return self.world.messages.pop(0) if self.world.messages else None

    def consumer_group_metadata(self) -> str:
        return "the group"

    def committed(self, places: list[TopicPartition], seconds: float) -> list[TopicPartition]:
        assert seconds == module.HANDOVER_SECONDS
        return self.world.committed

    def assign(self, places: list[TopicPartition]) -> None:
        self.world.assigned = places

    def unassign(self) -> None:
        self.world.step("unassign")

    def close(self) -> None:
        self.world.step("close consumer")


class FakeStore:
    def __init__(self, world: World) -> None:
        self.world = world

    def read(self, card_id: int) -> StoredHistory:
        assert card_id == 7
        self.world.step("read")
        return self.world.kept

    def save(self, previous: StoredHistory, history: CardHistory) -> StoredHistory:
        assert previous == self.world.kept
        if history != previous.history:
            self.world.kept = StoredHistory(history, previous.version + 1)
        # After keeping it, because a save that fails can still be there.
        self.world.step("save")
        return self.world.kept

    def close(self) -> None:
        self.world.step("close store")


@pytest.fixture
def world(monkeypatch: pytest.MonkeyPatch) -> World:
    made = World()
    monkeypatch.setattr(module, "AdminClient", lambda _: None)
    monkeypatch.setattr(module, "prepare_topic", lambda _, name, __: made.step(f"prepare {name}"))
    monkeypatch.setattr(module, "Producer", lambda settings: FakeProducer(made, settings))
    monkeypatch.setattr(module, "Consumer", lambda settings: FakeConsumer(made, settings))
    monkeypatch.setattr(module, "OnlineStore", lambda *_: FakeStore(made))
    monkeypatch.setattr(module, "time", made)
    return made


@pytest.fixture
def updater(world: World) -> Iterator[Updater]:
    with Updater("t", broker="b", store="s") as opened:
        world.steps.clear()
        yield opened


ONE_EVENT = ["begin", "offset", "read", "publish", "flush", "save", "commit"]


def test_the_offset_is_reserved_first_and_confirmed_last(world: World, updater: Updater) -> None:
    world.messages = [FakeMessage(encode(EVENT))]
    assert updater.update_next(1.0)
    assert world.steps == ONE_EVENT
    assert world.kept.history.transactions == (EARLIER, EVENT.card_transaction())
    ((topic, content, key, partition),) = world.published
    assert (topic, key, partition) == ("t-features", *place_of(7))
    assert json.loads(content)["trans_num"] == "new"
    assert not updater.update_next(1.0)
    assert world.steps == ONE_EVENT


def test_an_event_that_is_already_in_the_history_gives_the_same_features(
    world: World, updater: Updater
) -> None:
    world.messages = [FakeMessage(encode(EVENT)), FakeMessage(encode(EVENT))]
    assert updater.update_next(1.0)
    after_one = world.kept
    assert updater.update_next(1.0)
    assert world.published[0] == world.published[1]
    assert world.kept == after_one


@pytest.mark.parametrize("step", ["read", "save"])
def test_after_an_error_of_the_store_the_same_event_is_repeated(
    world: World, updater: Updater, step: str, caplog: pytest.LogCaptureFixture
) -> None:
    world.messages = [FakeMessage(encode(EVENT)), FakeMessage(b"the next one")]
    world.problems = {step: [OnlineStoreError("It is down"), OnlineStoreError("It is down")]}
    assert updater.update_next(1.0)
    if step == "read":
        again = ["read", "wait", "read", "wait", "read", "publish", "flush", "save"]
    else:
        again = ["read", "publish", "flush", "save", "wait", "read", "save", "wait", "read", "save"]
    assert world.steps == ["begin", "offset", *again, "commit"]
    assert len(world.messages) == len(world.published) == 1
    assert world.kept.history.transactions == (EARLIER, EVENT.card_transaction())
    assert caplog.messages == ["It is down. The same event is tried again"] * 2


@pytest.mark.parametrize("begins_after", [0.0, 1.0])
def test_a_store_that_stays_down_ends_the_updater_with_the_event_unconfirmed(
    world: World, updater: Updater, monkeypatch: pytest.MonkeyPatch, begins_after: float
) -> None:
    world.messages = [FakeMessage(encode(EVENT)), FakeMessage(encode(EVENT))]

    def begin(_: object) -> None:
        world.clock += begins_after

    monkeypatch.setattr(FakeProducer, "begin_transaction", begin)
    world.problems = {"read": [OnlineStoreError("It is down")] * 100}
    with pytest.raises(UpdateError, match="failed for too long"):
        updater.update_next(1.0)
    # Every 2 seconds, up to second 14 or second 15, which is still in time.
    assert world.steps.count("read") == 8
    assert "commit" not in world.steps
    # The next event would confirm this one too.
    with pytest.raises(UpdateError, match="Start a new one"):
        updater.update_next(1.0)
    assert len(world.messages) == 1


@pytest.mark.parametrize(("late", "is_saved"), [(15.0, True), (15.1, False)])
def test_no_save_starts_near_the_end_of_the_transaction(
    world: World, updater: Updater, monkeypatch: pytest.MonkeyPatch, late: float, is_saved: bool
) -> None:
    world.messages = [FakeMessage(encode(EVENT))]
    flush = FakeProducer.flush

    def slow(producer: FakeProducer, seconds: float) -> int:
        world.clock += late
        return flush(producer, seconds)

    monkeypatch.setattr(FakeProducer, "flush", slow)
    if is_saved:
        assert updater.update_next(1.0)
    else:
        with pytest.raises(UpdateError, match="no time left"):
            updater.update_next(1.0)
    assert ("save" in world.steps) == is_saved
    assert ("commit" in world.steps) == is_saved


def test_the_time_of_a_save_counts_from_before_the_transaction(
    world: World, updater: Updater, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.messages = [FakeMessage(encode(EVENT))]

    def slow(*_: object) -> None:
        world.clock += 15.1

    monkeypatch.setattr(FakeProducer, "begin_transaction", slow)
    with pytest.raises(UpdateError, match="no time left"):
        updater.update_next(1.0)
    assert "save" not in world.steps


def test_the_limits_leave_time_for_a_late_save_and_for_the_next_owner() -> None:
    last_write_ends = module.SAVE_SECONDS + module.STORE_SECONDS
    assert last_write_ends + 10 <= module.TRANSACTION_SECONDS
    assert module.TRANSACTION_SECONDS + 20 <= module.HANDOVER_SECONDS
    assert module.HANDOVER_SECONDS + module.TRANSACTION_SECONDS < module.POLL_SECONDS


def test_a_history_changed_by_someone_else_is_an_error(
    world: World, updater: Updater, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.messages = [FakeMessage(encode(EVENT))]

    def other_writer(_: float) -> None:
        extra = CardTransaction("extra", 7, NOW - timedelta(hours=1), 9.0)
        world.kept = StoredHistory(CardHistory(7, (EARLIER, extra)), version=2)

    world.problems = {"save": [OnlineStoreError("It is down")]}
    monkeypatch.setattr(world, "sleep", other_writer)
    with pytest.raises(UpdateError, match="changed by another program"):
        updater.update_next(1.0)
    assert "commit" not in world.steps


def test_a_late_write_over_a_newer_history_is_noticed(world: World, updater: Updater) -> None:
    first = world.kept
    later = replace(EVENT, transaction_id="later", time=NOW + timedelta(hours=1))
    world.messages = [FakeMessage(encode(EVENT)), FakeMessage(encode(later))]
    assert updater.update_next(1.0)
    world.kept = first
    with pytest.raises(UpdateError, match="lost a history"):
        updater.update_next(1.0)
    assert len(world.published) == 1


def test_what_was_saved_before_the_partitions_changed_is_forgotten(
    world: World, updater: Updater
) -> None:
    first = world.kept
    world.messages = [FakeMessage(encode(EVENT)), FakeMessage(encode(EVENT))]
    assert updater.update_next(1.0)
    world.subscribed["on_assign"](FakeConsumer(world, {}), [])
    # Such as a store that was loaded again in between.
    world.kept = first
    assert updater.update_next(1.0)


REFUSED = {
    "no content": (FakeMessage(None), "not an event"),
    "not an event": (FakeMessage(MARKER.encode()), "not an event"),
    "key of another card": (FakeMessage(encode(EVENT), (b"8", place_of(7)[1])), "partition of its"),
    "another partition": (
        FakeMessage(encode(EVENT), (b"7", (place_of(7)[1] + 1) % 4)),
        "partition of its",
    ),
    "error of the broker": (
        FakeMessage(None, problem=KafkaError(KafkaError._AUTO_OFFSET_RESET)),
        "The broker at b failed",
    ),
}


@pytest.mark.parametrize("name", REFUSED)
def test_a_message_that_cannot_be_used_stops_the_updater(
    world: World, updater: Updater, name: str
) -> None:
    message, reason = REFUSED[name]
    world.messages = [message, FakeMessage(encode(EVENT))]
    with pytest.raises(UpdateError, match=reason) as raised:
        updater.update_next(1.0)
    assert MARKER not in str(raised.value)
    assert world.steps == []
    with pytest.raises(UpdateError, match="Start a new one"):
        updater.update_next(1.0)


def test_an_event_older_than_the_history_is_refused(world: World, updater: Updater) -> None:
    """Its features would need transactions that may be gone, or would see the future."""
    old = replace(EVENT, time=NOW - timedelta(days=1))
    world.messages = [FakeMessage(encode(old))]
    with pytest.raises(UpdateError, match="older than the latest one"):
        updater.update_next(1.0)
    assert world.steps == ["begin", "offset", "read"]


@pytest.mark.parametrize("step", ["begin", "offset", "publish", "flush", "commit"])
def test_an_error_of_the_broker_stops_the_updater(
    world: World, updater: Updater, step: str
) -> None:
    world.messages = [FakeMessage(encode(EVENT))]
    world.problems = {step: [KafkaException(KafkaError(KafkaError._FENCED))]}
    with pytest.raises(UpdateError, match="The broker at b failed"):
        updater.update_next(1.0)
    assert world.steps == ONE_EVENT[: ONE_EVENT.index(step) + 1]


@pytest.mark.parametrize("problem", ["error", "late"])
def test_features_that_were_not_delivered_stop_it_before_the_save(
    world: World, updater: Updater, problem: str
) -> None:
    world.messages = [FakeMessage(encode(EVENT))]
    if problem == "error":
        world.not_delivered = KafkaError(KafkaError.MSG_SIZE_TOO_LARGE)
    else:
        world.not_flushed = 1
    with pytest.raises(UpdateError, match="The broker"):
        updater.update_next(1.0)
    assert world.steps == ["begin", "offset", "read", "publish", "flush"]


def test_it_starts_where_the_group_stopped_or_at_the_first_event(
    world: World, updater: Updater
) -> None:
    world.committed = [TopicPartition("t", 0, -1001), TopicPartition("t", 1, 9)]
    # As the client calls it, with a consumer and the new partitions.
    world.subscribed["on_assign"](FakeConsumer(world, {}), [])
    assert [(p.partition, p.offset) for p in world.assigned] == [(0, 0), (1, 9)]


def test_an_offset_that_is_not_known_is_an_error(world: World, updater: Updater) -> None:
    class Unknown:
        error = KafkaError(KafkaError.UNSTABLE_OFFSET_COMMIT)
        offset = -1001

    world.committed = [Unknown()]
    with pytest.raises(KafkaException):
        world.subscribed["on_assign"](FakeConsumer(world, {}), [])
    assert world.assigned == []


def test_a_partition_is_let_go(world: World, updater: Updater) -> None:
    world.subscribed["on_revoke"](FakeConsumer(world, {}), [])
    assert world.steps == ["unassign"]


def test_how_the_clients_are_set(world: World) -> None:
    with Updater("t", broker="b", store="s"), Updater("t", broker="b", store="s"):
        pass
    assert world.steps[:3] == ["prepare t", "prepare t-features", "init"]
    assert world.steps[-2:] == ["close consumer", "close store"]
    assert world.subscribed["topics"] == ["t"]
    first, consumer, second, _ = world.settings
    assert first["bootstrap.servers"] == consumer["bootstrap.servers"] == "b"
    # A process never ends the transaction of another one.
    assert first["transactional.id"] != second["transactional.id"]
    assert first["transaction.timeout.ms"] == 30_000
    assert consumer["group.id"] == "t-updater"
    assert consumer["isolation.level"] == "read_committed"
    assert consumer["enable.auto.commit"] is False
    assert consumer["auto.offset.reset"] == "error"
    assert consumer["session.timeout.ms"] == 10_000
    assert consumer["max.poll.interval.ms"] == 120_000


@pytest.mark.parametrize(
    ("problem", "reason"),
    [
        (KafkaException(KafkaError(KafkaError._TRANSPORT)), "The broker at b failed"),
        (TimeoutError(), "did not answer in time"),
        (TopicError("Other settings"), "Other settings"),
    ],
)
def test_a_start_that_fails_is_an_error(world: World, problem: Exception, reason: str) -> None:
    world.problems = {"prepare t": [problem]}
    with pytest.raises(UpdateError, match=reason):
        Updater("t", broker="b", store="s")


# Features


def test_a_new_card_has_missing_values_and_not_zeros() -> None:
    # Written by hand. Counts and sums of nothing are zero, and what does not exist is null.
    assert json.loads(encode_features(EVENT, CardHistory(7))) == {
        "trans_num": "new",
        "card_id": 7,
        "amt": 20.5,
        "category": "travel",
        "card_count_1h": 0,
        "card_amount_sum_1h": 0.0,
        "card_amount_mean_1h": None,
        "card_count_1d": 0,
        "card_amount_sum_1d": 0.0,
        "card_amount_mean_1d": None,
        "card_count_7d": 0,
        "card_amount_sum_7d": 0.0,
        "card_amount_mean_7d": None,
        "card_count_30d": 0,
        "card_amount_sum_30d": 0.0,
        "card_amount_mean_30d": None,
        "card_seconds_since_last": None,
        "distance_to_merchant_km": 0.0,
        "hour_of_day": 12,
    }


def test_the_features_are_the_ones_of_the_batch_in_the_same_order() -> None:
    event = replace(EVENT, merchant_latitude=11.3, amount=0.1 + 0.2)
    history = CardHistory(7, (EARLIER, CardTransaction("tied", 7, NOW, 3.0)))
    found = json.loads(encode_features(event, history))
    rows = [replace(event, transaction_id="old", time=EARLIER.time, amount=4.5), event]
    frame = pd.DataFrame(
        [[row.transaction_id, row.card_id, row.time, row.amount, row.category] for row in rows],
        columns=list(COLUMNS[:5]),
    ).assign(lat=10.0, long=20.0, merch_lat=11.3, merch_long=20.0)
    batch = build_model_inputs(frame).iloc[1].to_dict()
    assert list(found)[2:] == list(batch)
    assert found["card_count_1h"] == 0
    assert found["card_amount_mean_1h"] is None
    assert found["card_count_1d"] == 1
    assert found["card_seconds_since_last"] == 7200.0
    for name, value in batch.items():
        assert found[name] == (None if pd.isna(value) else value), name


def test_who_sent_a_transaction_never_changes_its_features() -> None:
    history = CardHistory(7, (EARLIER,))
    sent = replace(EVENT, delivery=Delivery(datetime(2026, 12, 29, tzinfo=UTC), "replay-driver"))
    received = decode(encode(sent))
    assert received.delivery == sent.delivery
    assert encode_features(received, history) == encode_features(EVENT, history)


# The command


def run_main(monkeypatch: pytest.MonkeyPatch, outcomes: list[bool | BaseException]) -> list[object]:
    opened: list[object] = []

    class Scripted:
        def __init__(self, topic: str, *, broker: str, store: str) -> None:
            opened.extend([topic, broker, store])

        def __enter__(self) -> "Scripted":
            return self

        def __exit__(self, *_: object) -> None:
            opened.append("closed")

        def update_next(self, _: float) -> bool:
            outcome = outcomes.pop(0)
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

    monkeypatch.setattr(module, "Updater", Scripted)
    monkeypatch.setattr(sys, "argv", ["updater", "transactions-validation"])
    module.main()
    return opened


def test_the_command_goes_on_until_it_is_interrupted(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    opened = run_main(monkeypatch, [False, *[True] * 1001, False, KeyboardInterrupt()])
    assert opened == [
        "transactions-validation",
        "127.0.0.1:9092",
        "http://127.0.0.1:6566",
        "closed",
    ]
    assert caplog.messages == ["1000 updated", "Stopped after 1001"]


def test_the_command_fails_with_the_reason(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    with pytest.raises(SystemExit) as stopped:
        run_main(monkeypatch, [True, UpdateError("The reason")])
    assert stopped.value.code == 1
    assert caplog.messages == ["The reason"]
