"""The services of compose.yaml, used from this machine as the platform will use them."""

import socket
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx
import pytest
from confluent_kafka import Consumer, KafkaError, Producer
from confluent_kafka.admin import AdminClient
from confluent_kafka.cimpl import NewTopic

pytestmark = pytest.mark.stack

FEAST = "http://127.0.0.1:6566"
BROKER: dict[str, str | int | float | bool] = {"bootstrap.servers": "127.0.0.1:9092"}
SECONDS = 15.0
# Feast calls a key that was never written PRESENT. Only this time tells it apart.
NEVER_WRITTEN = "1970-01-01T00:00:00Z"


def read(check_id: str) -> tuple[str | None, bool]:
    """The value, and whether it was ever written."""
    response = httpx.post(
        f"{FEAST}/get-online-features",
        json={"features": ["stack_check:value"], "entities": {"check_id": [check_id]}},
        timeout=SECONDS,
    )
    response.raise_for_status()
    body = response.json()
    result = body["results"][body["metadata"]["feature_names"].index("value")]
    return result["values"][0], result["event_timestamps"][0] != NEVER_WRITTEN


def write(check_id: str, value: str) -> None:
    row = {
        "check_id": [check_id],
        "value": [value],
        "event_timestamp": [datetime.now(UTC).isoformat()],
    }
    httpx.post(
        f"{FEAST}/write-to-online-store",
        json={"feature_view_name": "stack_check", "df": row},
        timeout=SECONDS,
    ).raise_for_status()


@pytest.fixture
def topic() -> Iterator[str]:
    name = f"stack-check-{uuid.uuid4()}"
    admin = AdminClient(BROKER)
    created = admin.create_topics([NewTopic(name, 1, 1)], request_timeout=SECONDS)
    created[name].result(SECONDS)
    yield name
    admin.delete_topics([name], request_timeout=SECONDS)[name].result(SECONDS)


def test_a_value_is_written_and_read_through_feast() -> None:
    check_id, value = str(uuid.uuid4()), str(uuid.uuid4())
    assert read(check_id) == (None, False)
    write(check_id, value)
    assert read(check_id) == (value, True)


def test_redis_answers_on_its_own_port() -> None:
    with socket.create_connection(("127.0.0.1", 6379), timeout=SECONDS) as connection:
        connection.sendall(b"PING\r\n")
        assert connection.recv(16) == b"+PONG\r\n"


def test_the_broker_returns_the_events_in_order(topic: str) -> None:
    sent = [f"event {number}".encode() for number in range(20)]
    producer = Producer({**BROKER, "message.timeout.ms": int(SECONDS * 1000)})
    for value in sent:
        producer.produce(topic, key=b"card", value=value)
    assert producer.flush(SECONDS) == 0

    consumer = Consumer({**BROKER, "group.id": topic, "auto.offset.reset": "earliest"})
    try:
        consumer.subscribe([topic])
        messages = consumer.consume(len(sent), SECONDS)
    finally:
        consumer.close()
    assert [message.error() for message in messages] == [None] * len(sent)
    assert [message.value() for message in messages] == sent


def test_a_topic_that_does_not_exist_is_not_created() -> None:
    name = f"stack-check-{uuid.uuid4()}"
    # Asking for a topic by name is what creates it when the broker allows it.
    topics = AdminClient(BROKER).list_topics(name, timeout=SECONDS).topics
    error = topics[name].error
    assert error is not None
    assert error.code() == KafkaError.UNKNOWN_TOPIC_OR_PART
