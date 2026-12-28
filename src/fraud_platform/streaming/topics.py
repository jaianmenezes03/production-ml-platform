"""How the topics of the platform are created, and where the events of a card go."""

from confluent_kafka import KafkaError, KafkaException, consistent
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
