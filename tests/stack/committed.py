"""Reads a whole topic for the tests, apart from the code that they check."""

import time
import uuid

from confluent_kafka import Consumer, KafkaError, Message, TopicPartition


def _reader(broker: str, isolation: str) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": broker,
            "group.id": f"test-{uuid.uuid4()}",
            "enable.auto.commit": False,
            "isolation.level": isolation,
            "enable.partition.eof": True,
        }
    )


def ends_of(broker: str, topic: str, seconds: float) -> dict[int | None, int]:
    """Where each partition really ends, also for what a reader of committed events cannot see."""
    consumer = _reader(broker, "read_uncommitted")
    try:
        partitions = consumer.list_topics(topic, timeout=seconds).topics[topic].partitions
        return {
            number: consumer.get_watermark_offsets(TopicPartition(topic, number), seconds)[1]
            for number in partitions
        }
    finally:
        consumer.close()


def committed(broker: str, topic: str, seconds: float) -> list[Message]:
    """Every committed event, in order inside each partition.

    Right after a commit the broker can say that a partition ended before its last events. So the
    end only counts at the offset where the partition really ends. It cannot be reached while a
    transaction is open, so end it first.
    """
    ends = ends_of(broker, topic, seconds)
    consumer = _reader(broker, "read_committed")
    found = []
    try:
        consumer.assign([TopicPartition(topic, number, 0) for number in range(len(ends))])
        unread = set(ends)
        deadline = time.monotonic() + seconds
        while unread:
            assert time.monotonic() < deadline, f"Partitions {unread} were not read to the end"
            for message in consumer.consume(500, 0.1):
                error = message.error()
                if error is None:
                    found.append(message)
                    continue
                assert error.code() == KafkaError._PARTITION_EOF
                if (message.offset() or 0) >= ends[message.partition()]:
                    unread.discard(message.partition())
    finally:
        consumer.close()
    return found
