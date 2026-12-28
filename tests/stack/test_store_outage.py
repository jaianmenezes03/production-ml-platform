"""The online store while its services stop, on a private copy of Redis and Feast.

Feast can hold a write that failed and make it when Redis comes back. On the shared store that
would leave a made-up transaction in the history of a card, so these tests never use it.
"""

import random
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from test_feature_updates import (
    BROKER,
    ROWS,
    delete,
    expected_features,
    new_topic,
    published,
    send,
    transactions,
)

from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.online_store import OnlineStore, OnlineStoreError, StoredHistory
from fraud_platform.streaming.updater import Updater

pytestmark = pytest.mark.stack

ROOT = Path(__file__).parents[2]
SHARED_PORT = "6566"
NOW = datetime(2020, 6, 1, 12)
# Free ports of this machine, so that the copy runs beside the shared stack.
PRIVATE_PORTS = """
services:
  redis:
    ports: !override ["127.0.0.1::6379"]
  feast:
    ports: !override ["127.0.0.1:{feast}:6566"]
"""
Compose = Callable[..., str]


@contextmanager
def private_copy(folder: Path, feast_port: str = "") -> Iterator[Compose]:
    """Without a port, Docker gives a new one each time that the container starts."""
    ports = folder / "ports.yaml"
    ports.write_text(PRIVATE_PORTS.format(feast=feast_port), encoding="utf-8")
    # The name of the project separates the containers, the network and the volumes.
    project = f"fraud-outage-{uuid.uuid4().hex}"
    files = ["-f", str(ROOT / "compose.yaml"), "-f", str(ports)]

    def run(*arguments: str) -> str:
        command = ["docker", "compose", "-p", project, *files, *arguments]
        result = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", timeout=150, check=False
        )
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    try:
        run("up", "--build", "--wait", "--wait-timeout", "120", "redis", "feast")
        yield run
    finally:
        run("down", "--volumes", "--timeout", "2")


@pytest.fixture(scope="module")
def compose(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Compose]:
    with private_copy(tmp_path_factory.mktemp("outage")) as copy:
        yield copy


def address(compose: Compose) -> str:
    published = compose("port", "feast", "6566")
    assert not published.endswith(f":{SHARED_PORT}")
    return f"http://{published}"


def wait_until_healthy(compose: Compose) -> None:
    # `up --wait` gives up at once on a container that was paused, because its last check failed.
    limit = time.monotonic() + 60
    while compose("ps", "--format", "{{.Health}}").split() != ["healthy", "healthy"]:
        assert time.monotonic() < limit, "the private copy did not recover"
        time.sleep(0.5)


def following(stored: StoredHistory) -> CardHistory:
    number = len(stored.history.transactions)
    card = stored.history.card_id
    return stored.history.add(
        CardTransaction(f"made-up {number}", card, NOW + timedelta(hours=number), 1.5)
    )


def assert_every_call_fails(store: OnlineStore, kept: StoredHistory, new: int) -> None:
    with pytest.raises(OnlineStoreError):
        store.read(kept.history.card_id)
    with pytest.raises(OnlineStoreError):
        store.read(new)
    with pytest.raises(OnlineStoreError):
        store.save(kept, following(kept))


@pytest.mark.parametrize(
    ("service", "stop", "start"),
    [("redis", "stop", "start"), ("redis", "pause", "unpause"), ("feast", "stop", "start")],
)
def test_a_service_that_is_down_is_an_error_and_never_an_empty_history(
    compose: Compose, service: str, stop: str, start: str
) -> None:
    # The cases share the copy, so each one has its own cards.
    known, new = random.SystemRandom().sample(range(1, 2**62), 2)
    with OnlineStore(address(compose), seconds=3) as store:
        first = store.read(known)
        kept = store.save(first, following(first))

        compose(stop, service)
        assert_every_call_fails(store, kept, new)

        compose(start, service)
        wait_until_healthy(compose)

    # A new port can be given to a container that starts again.
    with OnlineStore(address(compose), seconds=10) as store:
        # The write that failed may have arrived by now. Repeating it gives one history either way.
        saved = store.save(kept, following(kept))
        assert store.read(known) == saved
        assert len(saved.history.transactions) == 2
        assert store.read(new) == StoredHistory(CardHistory(new), version=0)


def test_the_updater_repeats_the_same_event_until_redis_is_back(compose: Compose) -> None:
    card = random.SystemRandom().randrange(1, 2**62)
    frame = transactions([card])
    topic = new_topic()
    try:
        send(topic, frame)
        with Updater(topic, broker=BROKER, store=address(compose)) as updater:
            done = 0
            while done < 10:
                done += updater.update_next(1.0)
            compose("pause", "redis")
            back = threading.Timer(5, compose, ["unpause", "redis"])
            back.start()
            start = time.monotonic()
            # One call, so the event that failed is the one that ends well.
            assert updater.update_next(1.0)
            assert time.monotonic() - start > 3
            back.join()
            while done < ROWS - 1:
                done += updater.update_next(1.0)
        assert published(topic) == expected_features(frame)
        with OnlineStore(address(compose), seconds=10) as store:
            found = store.read(card)
        assert [kept.transaction_id for kept in found.history.transactions] == list(
            frame["trans_num"]
        )
    finally:
        delete(topic)
