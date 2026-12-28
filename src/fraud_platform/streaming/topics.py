"""How the topics of the platform are created and read, and where the events of a card go."""

import time
from collections.abc import Iterator, Mapping

from confluent_kafka import (
    Consumer,
    KafkaError,
    KafkaException,
    Message,
    TopicPartition,
    consistent,
)
from confluent_kafka.admin import AdminClient
from confluent_kafka.admin._config import ConfigResource
from confluent_kafka.cimpl import NewTopic

DEFAULT_BROKER = "127.0.0.1:9092"
PARTITIONS = 4
# Everything is kept. Compaction would leave only the latest event of each card.
TOPIC_SETTINGS = {"cleanup.policy": "delete", "retention.ms": "-1", "retention.bytes": "-1"}


class TopicError(RuntimeError):
    """The topic cannot be used."""


def place_of(card_id: int) -> tuple[bytes, int]:
    """The key and the partition of every event of a card."""
    key = str(card_id).encode()
    # The default rule of the client for a key, so other producers would agree with it.
    return key, consistent(key, PARTITIONS)


def prepare_topic(admin: AdminClient, topic: str, seconds: float) -> None:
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
        raise TopicError(
            f"The topic {topic} exists with other settings. It needs {PARTITIONS} partitions and "
            + ", ".join(f"{name}={value}" for name, value in TOPIC_SETTINGS.items())
        )


def _reader(broker: str, topic: str, isolation: str) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": broker,
            # Required by the client. No offset is ever saved under it.
            "group.id": f"reader-{topic}",
            "enable.auto.commit": False,
            "isolation.level": isolation,
            "enable.partition.eof": True,
            # An offset that is gone means that events were deleted.
            "auto.offset.reset": "error",
        }
    )


def ends_of(broker: str, topic: str, seconds: float) -> dict[int | None, int]:
    """Where each partition ends, with transactions that are still open."""
    consumer = _reader(broker, topic, "read_uncommitted")
    try:
        return {
            number: consumer.get_watermark_offsets(TopicPartition(topic, number), seconds)[1]
            for number in range(PARTITIONS)
        }
    finally:
        consumer.close()


def read_committed(
    broker: str, topic: str, ends: Mapping[int | None, int], seconds: float
) -> Iterator[Message]:
    """Every committed event up to `ends`, in order inside each partition."""
    consumer = _reader(broker, topic, "read_committed")
    try:
        consumer.assign([TopicPartition(topic, number, 0) for number in range(PARTITIONS)])
        unread = set(ends)
        deadline = time.monotonic() + seconds
        while unread:
            messages = consumer.consume(1000, 0.1)
            if messages:
                deadline = time.monotonic() + seconds
            elif time.monotonic() > deadline:
                raise TopicError(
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
