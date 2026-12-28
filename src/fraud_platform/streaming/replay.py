"""Sends the transactions of a split to the broker, in time order and once each.

It can be stopped at any moment and started again. The next run fences the previous one, compares
what the topic has with the file and sends only the rest.
"""

import argparse
import logging
import sys
import time
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

from confluent_kafka import (
    Consumer,
    KafkaError,
    KafkaException,
    Message,
    Producer,
    TopicPartition,
    consistent,
)
from confluent_kafka.admin import AdminClient
from confluent_kafka.admin._config import ConfigResource
from confluent_kafka.cimpl import NewTopic

from fraud_platform.ingestion.split import DEFAULT_TARGET as DEFAULT_SPLITS
from fraud_platform.ingestion.splits import (
    TRAIN,
    VALIDATION,
    SplitFileError,
    manifest_checksums,
    read_split,
)
from fraud_platform.streaming.events import EventError, TransactionEvent, encode, events_of

logger = logging.getLogger(__name__)

DEFAULT_BROKER = "127.0.0.1:9092"
# The test split was opened once, for the final report, and stays closed.
SPLITS = (TRAIN, VALIDATION)
PARTITIONS = 4
# Everything is kept. Compaction would leave only the latest event of each card.
TOPIC_SETTINGS = {"cleanup.policy": "delete", "retention.ms": "-1", "retention.bytes": "-1"}
EVENTS_PER_TRANSACTION = 10_000
# The limit of each call to the broker.
SECONDS = 30.0
# After this the broker gives up a transaction left open, and readers go on. Never below the limit
# of a call.
TRANSACTION_SECONDS = 60


class ReplayError(RuntimeError):
    """The replay cannot start or go on. Never carries values from the data."""


@dataclass(frozen=True)
class ReplayResult:
    already_there: int
    sent: int


@dataclass(frozen=True)
class _Record:
    partition: int
    key: bytes
    value: bytes


def default_topic(split: str) -> str:
    return f"transactions-{split}"


def _record(event: TransactionEvent) -> _Record:
    key = str(event.card_id).encode()
    # The default rule of the client for a key, so other producers would agree with it.
    return _Record(consistent(key, PARTITIONS), key, encode(event))


def _records(events: Sequence[TransactionEvent]) -> list[_Record]:
    if any(later.time < event.time for event, later in pairwise(events)):
        raise ReplayError("The transactions of the split are not in order of time")
    if len({event.transaction_id for event in events}) != len(events):
        raise ReplayError("The split has a repeated transaction")
    return [_record(event) for event in events]


def _prepare_topic(admin: AdminClient, topic: str, seconds: float) -> None:
    """Create the topic, or require that the one that exists has the same settings."""
    new = NewTopic(topic, PARTITIONS, config=TOPIC_SETTINGS)
    try:
        admin.create_topics([new], request_timeout=seconds)[topic].result(seconds)
    except KafkaException as error:
        if error.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
            raise
    resource = ConfigResource(ConfigResource.Type.TOPIC, topic)
    settings = admin.describe_configs([resource], request_timeout=seconds)[resource].result(seconds)
    found = {name: settings[name].value for name in TOPIC_SETTINGS if name in settings}
    partitions = len(admin.list_topics(topic, timeout=seconds).topics[topic].partitions)
    if found != TOPIC_SETTINGS or partitions != PARTITIONS:
        raise ReplayError(
            f"The topic {topic} exists with other settings. It needs {PARTITIONS} partitions and "
            + ", ".join(f"{name}={value}" for name, value in TOPIC_SETTINGS.items())
        )


def _consumer(broker: str, topic: str, isolation: str) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": broker,
            # Required by the client. No offset is ever saved under it.
            "group.id": f"replay-{topic}",
            "enable.auto.commit": False,
            "isolation.level": isolation,
            "enable.partition.eof": True,
            # An offset that is gone means that events were deleted.
            "auto.offset.reset": "error",
        }
    )


def _ends(broker: str, topic: str, seconds: float) -> dict[int | None, int]:
    """Where each partition ends, with transactions that are still open."""
    consumer = _consumer(broker, topic, "read_uncommitted")
    try:
        return {
            number: consumer.get_watermark_offsets(TopicPartition(topic, number), seconds)[1]
            for number in range(PARTITIONS)
        }
    finally:
        consumer.close()


def _committed(
    broker: str, topic: str, ends: Mapping[int | None, int], seconds: float
) -> Iterator[Message]:
    """Every committed event, in order inside each partition."""
    consumer = _consumer(broker, topic, "read_committed")
    try:
        consumer.assign([TopicPartition(topic, number, 0) for number in range(PARTITIONS)])
        unread = set(ends)
        deadline = time.monotonic() + seconds
        while unread:
            messages = consumer.consume(1000, 0.1)
            if messages:
                deadline = time.monotonic() + seconds
            elif time.monotonic() > deadline:
                raise ReplayError(
                    f"The topic {topic} could not be read to the end in {seconds:g} seconds. The "
                    "broker stopped, or another program has a transaction open in it"
                )
            for message in messages:
                error = message.error()
                if error is None:
                    yield message
                elif error.code() != KafkaError._PARTITION_EOF:
                    raise KafkaException(error)
                # Markers of transactions take offsets too, so only the end that the broker reports
                # says that nothing is left. It comes early if a transaction is still open.
                elif (message.offset() or 0) >= ends[message.partition()]:
                    unread.discard(message.partition())
    finally:
        consumer.close()


def _count_same(
    messages: Iterable[Message], records: Sequence[_Record], topic: str
) -> Counter[int | None]:
    """How many events each partition has. They must be the first ones that the file puts there."""
    expected: dict[int | None, list[_Record]] = {number: [] for number in range(PARTITIONS)}
    for record in records:
        expected[record.partition].append(record)
    counts: Counter[int | None] = Counter()
    for message in messages:
        number = message.partition()
        # Empty after the last one, so an event too many is different as well.
        following = expected[number][counts[number] : counts[number] + 1]
        if [(record.key, record.value) for record in following] != [
            (message.key(), message.value())
        ]:
            raise ReplayError(
                f"The topic {topic} has content that this file does not put there, use another one"
            )
        counts[number] += 1
    return counts


def _not_sent(records: Sequence[_Record], counts: Counter[int | None]) -> list[_Record]:
    skip = counts.copy()
    rest = []
    for record in records:
        if skip[record.partition]:
            skip[record.partition] -= 1
        else:
            rest.append(record)
    return rest


def _send(producer: Producer, topic: str, records: Sequence[_Record], seconds: float) -> None:
    """One transaction. After an error it stays open, and the next run or the broker discards it."""
    failures: list[KafkaError] = []

    def delivered(error: KafkaError | None, _: Message) -> None:
        if error is not None:
            failures.append(error)

    producer.begin_transaction()
    for record in records:
        producer.produce(topic, record.value, record.key, record.partition, on_delivery=delivered)
    waiting = producer.flush(seconds)
    if failures:
        raise KafkaException(failures[0])
    if waiting:
        raise ReplayError(f"The broker did not confirm {waiting} events in {seconds:g} seconds")
    producer.commit_transaction(seconds)


def _replay(records: Sequence[_Record], broker: str, topic: str, seconds: float) -> ReplayResult:
    _prepare_topic(AdminClient({"bootstrap.servers": broker}), topic, seconds)
    producer = Producer(
        {
            "bootstrap.servers": broker,
            # One per topic. Two replays of the same topic can never write at the same time.
            "transactional.id": f"replay-{topic}",
            "transaction.timeout.ms": TRANSACTION_SECONDS * 1000,
            "message.timeout.ms": int(seconds * 1000),
        }
    )
    # Stops a replay that is still alive and settles what it left open. What is read next can no
    # longer be changed by it.
    producer.init_transactions(seconds)

    ends = _ends(broker, topic, seconds)
    counts = _count_same(_committed(broker, topic, ends, seconds), records, topic)
    rest = _not_sent(records, counts)
    already_there = len(records) - len(rest)
    for start in range(0, len(rest), EVENTS_PER_TRANSACTION):
        batch = rest[start : start + EVENTS_PER_TRANSACTION]
        _send(producer, topic, batch, seconds)
        logger.info("%d of %d", already_there + start + len(batch), len(records))
    return ReplayResult(already_there, len(rest))


def replay(
    folder: Path, split: str, *, broker: str, topic: str, seconds: float = SECONDS
) -> ReplayResult:
    """After it returns, the topic has every transaction of the split exactly once."""
    if split not in SPLITS:
        raise ReplayError(f"Only {' and '.join(SPLITS)} can be replayed")
    # The client reads zero and negative limits as no limit.
    if not 1 <= seconds <= TRANSACTION_SECONDS:
        raise ValueError(f"The time limit must be from 1 to {TRANSACTION_SECONDS} seconds")
    checksum = manifest_checksums(folder, [split])[split]
    records = _records(events_of(read_split(folder, split, checksum)))
    try:
        return _replay(records, broker, topic, seconds)
    except KafkaException as error:
        raise ReplayError(f"The broker at {broker} failed: {error.args[0].str()}") from error
    except TimeoutError as error:
        raise ReplayError(
            f"The broker at {broker} did not answer in {seconds:g} seconds"
        ) from error


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", help=" or ".join(SPLITS))
    parser.add_argument("--splits", type=Path, default=DEFAULT_SPLITS)
    parser.add_argument("--broker", default=DEFAULT_BROKER)
    parser.add_argument("--topic", help="transactions-<split> if not given")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    topic = arguments.topic or default_topic(arguments.split)
    try:
        result = replay(
            arguments.splits, arguments.split, broker=arguments.broker, topic=topic, seconds=SECONDS
        )
    except (EventError, ReplayError, SplitFileError) as error:
        logger.error("%s", error)
        sys.exit(1)
    logger.info("%s: %d already there, %d sent", topic, result.already_there, result.sent)


if __name__ == "__main__":
    main()
