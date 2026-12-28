"""Publishes the features of each transaction and keeps the history of its card up to date.

Each event has one transaction in the broker, with these steps in this order:

1. put the offset of the event in the transaction, still not confirmed
2. read the history of the card
3. publish the features
4. save the history
5. commit, which confirms the features and the offset together

A process that stops at any step leaves the event unconfirmed, and it is done again. The features
that it published are never seen by a reader of committed events, and a history that already has the
event does not change.

The first step is also what gives each card a single writer. The broker refuses it to an updater
that has lost the partition, before it reads or writes the history. Once it is accepted, the broker
gives the offset to no other updater until the transaction ends, so the next owner of the partition
waits. If this process died, the wait ends with the time limit of the transaction. A save only
starts early in that time, so it is over long before the next owner starts.

What is left is a save that is held for longer than that and made afterwards, by Feast or by a
process that froze right before it. Feast compares and writes in two steps, so it could replace a
newer history. An updater notices it only on the cards that it saved itself. See ADR-010.

Run a single topic at a time, because two topics can have the same cards.
"""

import argparse
import json
import logging
import sys
import time
import uuid
from dataclasses import astuple
from typing import Self, cast

import pandas as pd
from confluent_kafka import (
    Consumer,
    KafkaError,
    KafkaException,
    Message,
    Producer,
    TopicPartition,
)
from confluent_kafka.admin import AdminClient

from fraud_platform.features.history import CardHistory
from fraud_platform.features.model_inputs import add_behaviour
from fraud_platform.features.online_store import OnlineStore, OnlineStoreError
from fraud_platform.features.schema import CARD_ID, TRANSACTION_ID
from fraud_platform.streaming.events import COLUMNS, EventError, TransactionEvent, decode
from fraud_platform.streaming.topics import DEFAULT_BROKER, TopicError, place_of, prepare_topic

logger = logging.getLogger(__name__)

DEFAULT_STORE = "http://127.0.0.1:6566"
# The limit of each call to the broker.
BROKER_SECONDS = 10.0
# The limit of each call to the store. A save is two calls.
STORE_SECONDS = 3.0
# After this the broker ends the transaction of a process that died, and its partitions go on.
TRANSACTION_SECONDS = 30
# No save starts later than this. The rest of the transaction is time for Feast to finish a save
# whose answer never came.
SAVE_SECONDS = 15.0
# Before the store is tried again, so that a save that failed can finish first.
PAUSE_SECONDS = 2.0
# How long to wait for the offsets of the previous owner. The broker looks for expired transactions
# once in a while, so it takes more than the limit of a transaction.
HANDOVER_SECONDS = 60.0
# The broker takes the partitions of a process that is silent for this long. The transaction still
# protects the cards.
SESSION_SECONDS = 10
# Longer than a handover, or an updater that waits would lose its place.
POLL_SECONDS = 120


class UpdateError(RuntimeError):
    """The updater cannot go on. Never carries values from the data."""


def features_topic(topic: str) -> str:
    return f"{topic}-features"


def group_of(topic: str) -> str:
    return f"{topic}-updater"


def encode_features(event: TransactionEvent, history: CardHistory) -> bytes:
    """The inputs of the model as JSON. The ids say whose they are, and are never features."""
    row = pd.DataFrame([astuple(event)], columns=list(COLUMNS))
    inputs = add_behaviour(row, history.features_of(event.card_transaction()))
    values = {name: inputs[name].to_numpy().tolist()[0] for name in inputs.columns}
    # Only NaN is different from itself. A missing value has to stay missing, and never become zero.
    features = {name: None if value != value else value for name, value in values.items()}
    fields = {TRANSACTION_ID: event.transaction_id, CARD_ID: event.card_id, **features}
    return json.dumps(fields, separators=(",", ":"), allow_nan=False).encode()


class Updater:
    """One member of the group that shares the partitions of a topic. Not for several threads.

    After an error it does nothing more. A new one repeats the same event.
    """

    def __init__(self, topic: str, *, broker: str, store: str) -> None:
        self._topic = topic
        self._broker = broker
        self._can_go_on = True
        # The version of each card that this process saved.
        self._saved: dict[int, int] = {}
        try:
            admin = AdminClient({"bootstrap.servers": broker})
            for name in (topic, features_topic(topic)):
                prepare_topic(admin, name, BROKER_SECONDS)
            self._producer = Producer(
                {
                    "bootstrap.servers": broker,
                    # New for each process. With a fixed one, a restart would end the transaction
                    # of the process that died at once, while its last save could still arrive.
                    "transactional.id": f"{group_of(topic)}-{uuid.uuid4()}",
                    "transaction.timeout.ms": TRANSACTION_SECONDS * 1000,
                }
            )
            self._producer.init_transactions(BROKER_SECONDS)
        except KafkaException as error:
            raise self._broken(error) from error
        except TimeoutError:
            raise UpdateError(f"The broker at {broker} did not answer in time") from None
        except TopicError as error:
            raise UpdateError(str(error)) from None
        self._store = OnlineStore(store, STORE_SECONDS)
        self._consumer = Consumer(
            {
                "bootstrap.servers": broker,
                "group.id": group_of(topic),
                "enable.auto.commit": False,
                # Leaves out what a replay that was killed did not commit. The client also waits
                # for the offsets of open transactions only with this setting.
                "isolation.level": "read_committed",
                # An offset that is gone means that events were deleted.
                "auto.offset.reset": "error",
                "session.timeout.ms": SESSION_SECONDS * 1000,
                "max.poll.interval.ms": POLL_SECONDS * 1000,
            }
        )
        self._consumer.subscribe(
            [topic], on_assign=self._start_from_committed, on_revoke=self._let_go
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """A transaction left open stays open on purpose, and the next owner waits for its end."""
        self._consumer.close()
        self._store.close()

    def update_next(self, seconds: float) -> bool:
        """Wait up to `seconds` for an event and update its card. False if none came."""
        if not self._can_go_on:
            # The consumer is already past the event that failed.
            raise UpdateError("The updater stopped after an error. Start a new one")
        self._can_go_on = False
        try:
            message = self._consumer.poll(seconds)
            if message is not None:
                self._update(message)
        except KafkaException as error:
            raise self._broken(error) from error
        except EventError as error:
            raise UpdateError(f"The topic has something that is not an event. {error}") from None
        self._can_go_on = True
        return message is not None

    def _start_from_committed(self, consumer: Consumer, partitions: list[TopicPartition]) -> None:
        """Waits here while the previous owner has a transaction open."""
        places = consumer.committed(partitions, HANDOVER_SECONDS)
        for place in places:
            if place.error is not None:
                raise KafkaException(place.error)
            # Negative when the group never confirmed an event of the partition.
            place.offset = max(place.offset, 0)
        # Another updater may have saved the cards since then.
        self._saved.clear()
        consumer.assign(places)

    @staticmethod
    def _let_go(consumer: Consumer, _: list[TopicPartition]) -> None:
        """Runs between two events, so nothing is open. The client does the same without this, but
        then closing it can hang for ever in a process that was removed from the group."""
        consumer.unassign()

    def _update(self, message: Message) -> None:
        error = message.error()
        if error is not None:
            raise KafkaException(error)
        event = decode(message.value())
        key, partition = place_of(event.card_id)
        if (message.key(), message.partition()) != (key, partition):
            # The updater of another partition could write the same card.
            raise UpdateError("The topic has an event outside of the partition of its card")
        started = time.monotonic()
        self._producer.begin_transaction()
        self._producer.send_offsets_to_transaction(
            [TopicPartition(self._topic, partition, cast(int, message.offset()) + 1)],
            self._consumer.consumer_group_metadata(),
            BROKER_SECONDS,
        )
        self._update_card(event, started + SAVE_SECONDS)
        self._producer.commit_transaction(BROKER_SECONDS)

    def _update_card(self, event: TransactionEvent, last_save: float) -> None:
        """Try the same event until the store keeps it or there is no time for another save."""
        published = None
        while True:
            try:
                stored = self._store.read(event.card_id)
                if stored.version < self._saved.get(event.card_id, 0):
                    raise UpdateError("The store lost a history that was already saved")
                features = encode_features(event, stored.history)
                if published is None:
                    self._publish(event.card_id, features)
                    published = features
                elif features != published:
                    raise UpdateError("The history of the card was changed by another program")
                if time.monotonic() > last_save:
                    raise UpdateError("There was no time left to save the history safely")
                saved = self._store.save(stored, stored.history.add(event.card_transaction()))
                self._saved[event.card_id] = saved.version
                return
            except OnlineStoreError as error:
                if time.monotonic() + PAUSE_SECONDS > last_save:
                    raise UpdateError(f"The store failed for too long. {error}") from None
                logger.warning("%s. The same event is tried again", error)
                time.sleep(PAUSE_SECONDS)
            except ValueError as error:
                raise UpdateError(f"The event does not fit the history. {error}") from None

    def _publish(self, card_id: int, features: bytes) -> None:
        failures: list[KafkaError] = []

        def on_delivery(error: KafkaError | None, _: Message) -> None:
            if error is not None:
                failures.append(error)

        key, partition = place_of(card_id)
        self._producer.produce(
            features_topic(self._topic), features, key, partition, on_delivery=on_delivery
        )
        if self._producer.flush(BROKER_SECONDS):
            raise UpdateError("The broker did not take the features in time")
        if failures:
            raise KafkaException(failures[0])

    def _broken(self, error: KafkaException) -> UpdateError:
        return UpdateError(f"The broker at {self._broker} failed: {error.args[0].str()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Update the online features from a topic")
    parser.add_argument("topic", help="such as transactions-validation")
    parser.add_argument("--broker", default=DEFAULT_BROKER)
    parser.add_argument("--store", default=DEFAULT_STORE)
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # The client writes the address of each call.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    updated = 0
    try:
        with Updater(arguments.topic, broker=arguments.broker, store=arguments.store) as updater:
            while True:
                if updater.update_next(1.0):
                    updated += 1
                    if updated % 1000 == 0:
                        logger.info("%d updated", updated)
    except UpdateError as error:
        logger.error("%s", error)
        sys.exit(1)
    except KeyboardInterrupt:
        logger.info("Stopped after %d", updated)


if __name__ == "__main__":
    main()
