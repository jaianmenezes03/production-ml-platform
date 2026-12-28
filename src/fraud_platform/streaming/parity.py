"""Compares the online features of the whole validation split with the ones of the batch.

1. load the history that the training split leaves for each card
2. replay the validation split
3. run the updaters until every event is confirmed
4. compare every row that they published, and the final history of each card, with the batch
5. measure how long it takes to read a history, through Feast and straight from Redis

It can be stopped and started again, and goes on from where it was. The store has to be new or have
only the histories of the training split, because the later ones give other features. The test split
is never opened.
"""

import argparse
import json
import logging
import multiprocessing
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, fields
from functools import partial
from itertools import batched
from multiprocessing.process import BaseProcess
from pathlib import Path
from threading import Barrier
from typing import Any, cast

import numpy as np
import pandas as pd
import redis
import yaml
from confluent_kafka import Consumer, KafkaException, TopicPartition
from confluent_kafka.admin import AdminClient

from fraud_platform.features.history import CardHistory
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.features.online_store import (
    OnlineStore,
    OnlineStoreError,
    decode_history,
    final_histories,
    load_histories,
)
from fraud_platform.features.schema import CARD_ID, TRANSACTION_ID
from fraud_platform.ingestion.split import DEFAULT_TARGET as DEFAULT_SPLITS
from fraud_platform.ingestion.splits import (
    TRAIN,
    VALIDATION,
    SplitFileError,
    manifest_checksums,
    read_split,
)
from fraud_platform.streaming.events import EventError
from fraud_platform.streaming.replay import ReplayError, default_topic, replay
from fraud_platform.streaming.topics import (
    PARTITIONS,
    TopicError,
    ends_of,
    prepare_topic,
    read_committed,
)
from fraud_platform.streaming.updater import UpdateError, Updater, features_topic, group_of

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS = Path("configs/streaming.yaml")
# The limit of each call to a service.
SECONDS = 30.0
# Without a new confirmed event for this long, something is wrong. An updater can wait a minute for
# the partitions of another one.
STALLED_SECONDS = 180.0
LOG_SECONDS = 60.0
# The start of a history as `online_store` writes it. Feast puts a few bytes before it.
HISTORY_START = b'{"card_id":'


class ParityError(RuntimeError):
    """The comparison cannot be made. Never carries values from the data."""


@dataclass(frozen=True, kw_only=True)
class LatencySettings:
    reads: int
    clients: Sequence[int]
    limit_ms: float

    def __post_init__(self) -> None:
        if type(self.reads) is not int or self.reads < 1:
            raise ValueError("reads must be a whole number from 1")
        if (
            type(self.clients) is not list
            or not self.clients
            or any(type(count) is not int or count < 1 for count in self.clients)
        ):
            raise ValueError("clients must be a list of whole numbers from 1")
        if self.reads < max(self.clients):
            raise ValueError("reads must be enough for every client")
        if type(self.limit_ms) is not float or not 0 < self.limit_ms < float("inf"):
            raise ValueError("limit_ms must be a positive and finite float")


@dataclass(frozen=True, kw_only=True)
class Settings:
    broker: str
    store: str
    redis: str
    updaters: int
    tolerance: float
    latency: LatencySettings

    def __post_init__(self) -> None:
        if type(self.updaters) is not int or not 1 <= self.updaters <= PARTITIONS:
            raise ValueError(f"updaters must be a whole number from 1 to {PARTITIONS}")
        if type(self.tolerance) is not float or not 0 <= self.tolerance < 1:
            raise ValueError("tolerance must be a float from 0 to below 1")


def _require_names(kind: type, values: object, place: str) -> dict[str, Any]:
    expected = {field.name for field in fields(kind)}
    if not isinstance(values, dict) or values.keys() != expected:
        raise ValueError(f"{place} must have exactly these settings: {', '.join(sorted(expected))}")
    return values


def load_settings(path: Path) -> Settings:
    content = _require_names(Settings, yaml.safe_load(path.read_text(encoding="utf-8")), path.name)
    latency = _require_names(LatencySettings, content.pop("latency"), "latency")
    return Settings(latency=LatencySettings(**latency), **content)


@dataclass(frozen=True)
class Comparison:
    """`different` has the number of rows of each column whose value is not accepted."""

    rows: int
    missing: int
    repeated: int
    unknown: int
    different: Mapping[str, int]
    # Without any rounding at all.
    exact_rows: int
    # Between two numbers, as a share of the one of the batch.
    largest_difference: float

    @property
    def is_equal(self) -> bool:
        return not (self.missing or self.repeated or self.unknown or self.different)


def _numbers(values: Sequence[Any], name: str) -> np.ndarray:
    """A missing value is null in the topic and NaN in the batch."""
    if any(value is not None and type(value) not in (int, float) for value in values):
        raise ParityError(f"The topic has a value of {name} that is not a number")
    return np.array([np.nan if value is None else value for value in values], dtype="float64")


def compare(
    batch: pd.DataFrame, online: Sequence[Mapping[str, Any]], tolerance: float
) -> Comparison:
    """Columns of floats can differ by `tolerance`. All the others, and missing values, cannot."""
    ids = batch[TRANSACTION_ID].tolist()
    if not ids or len(set(ids)) != len(ids):
        raise ValueError("The batch needs at least one transaction, and each one once")
    names = set(batch.columns)
    if any(row.keys() != names for row in online):
        raise ParityError("The topic has a row without exactly the columns of the batch")

    by_id = {row[TRANSACTION_ID]: row for row in online}
    known = by_id.keys() & set(ids)
    both = batch[batch[TRANSACTION_ID].isin(known)]
    rows = [by_id[name] for name in both[TRANSACTION_ID]]
    different: dict[str, int] = {}
    is_exact = np.ones(len(rows), dtype=bool)
    largest = 0.0
    for name in both.columns:
        found = [row[name] for row in rows]
        if both[name].dtype.kind == "f":
            wanted, given = both[name].to_numpy(dtype="float64"), _numbers(found, name)
            is_same = (wanted == given) | (np.isnan(wanted) & np.isnan(given))
            distance = np.abs(given - wanted)
            is_accepted = is_same | (distance <= tolerance * np.abs(wanted))
            is_nonzero = ~is_same & np.isfinite(distance) & (wanted != 0)
            shares = distance[is_nonzero] / np.abs(wanted[is_nonzero])
            largest = max(largest, float(shares.max(initial=0.0)))
        else:
            # As Python values, because a float would make large ids equal. True is also equal to 1.
            pairs = zip(both[name].tolist(), found, strict=True)
            is_same = np.array([type(a) is type(b) and a == b for a, b in pairs], dtype=bool)
            is_accepted = is_same
        is_exact &= is_same
        if not is_accepted.all():
            different[str(name)] = int((~is_accepted).sum())
    return Comparison(
        rows=len(ids),
        missing=len(ids) - len(known),
        repeated=len(online) - len(by_id),
        unknown=len(by_id) - len(known),
        different=different,
        exact_rows=int(is_exact.sum()),
        largest_difference=largest,
    )


def batch_features(train: pd.DataFrame, validation: pd.DataFrame) -> pd.DataFrame:
    """The rows of validation, with the past that the training split gives to each card."""
    joined = pd.concat([train, validation], ignore_index=True)
    ids = joined[[TRANSACTION_ID, CARD_ID]]
    return pd.concat([ids, build_model_inputs(joined)], axis="columns").tail(len(validation))


def _group_reader(settings: Settings, topic: str) -> Consumer:
    return Consumer(
        {
            "bootstrap.servers": settings.broker,
            "group.id": group_of(topic),
            # The other level would wait while an updater has a transaction open.
            "isolation.level": "read_uncommitted",
        }
    )


def _confirmed(consumer: Consumer, topic: str) -> dict[int, int]:
    places = consumer.committed(
        [TopicPartition(topic, number) for number in range(PARTITIONS)], SECONDS
    )
    # Negative when the group never confirmed an event of the partition.
    return {place.partition: max(place.offset, 0) for place in places}


def _wait_for(updaters: Sequence[BaseProcess], settings: Settings, topic: str) -> None:
    """Until the group has confirmed the last event of each partition."""
    # Offsets also count the markers of transactions, so the end of a partition is never confirmed.
    goal = dict.fromkeys(range(PARTITIONS), 0)
    ends = ends_of(settings.broker, topic, SECONDS)
    for message in read_committed(settings.broker, topic, ends, SECONDS):
        goal[message.partition() or 0] = (message.offset() or 0) + 1
    with closing(_group_reader(settings, topic)) as reader:
        before = _confirmed(reader, topic)
        changed = logged = time.monotonic()
        while before != goal:
            if any(updater.exitcode is not None for updater in updaters):
                raise ParityError("An updater stopped. Run again to go on from here")
            time.sleep(1)
            now, confirmed = time.monotonic(), _confirmed(reader, topic)
            if confirmed != before:
                before, changed = confirmed, now
            elif now - changed > STALLED_SECONDS:
                raise ParityError(f"No event was confirmed in {STALLED_SECONDS:g} seconds")
            if now - logged > LOG_SECONDS:
                logged = now
                logger.info("%d of about %d", sum(confirmed.values()), sum(goal.values()))


def _update_until_killed(settings: Settings, topic: str) -> None:
    """Also ends if the program that started it was killed and could not stop it."""
    parent = multiprocessing.parent_process()
    try:
        with Updater(topic, broker=settings.broker, store=settings.store) as updater:
            while parent is not None and parent.is_alive():
                updater.update_next(1.0)
    except UpdateError as error:
        logger.error("%s", error)
        sys.exit(1)


def _update_all(settings: Settings, topic: str) -> None:
    context = multiprocessing.get_context("spawn")
    updaters = [
        context.Process(target=_update_until_killed, args=(settings, topic), daemon=True)
        for _ in range(settings.updaters)
    ]
    try:
        for updater in updaters:
            updater.start()
        _wait_for(updaters, settings, topic)
    finally:
        # An updater can be killed at any moment, and nothing is left to do after the last event.
        for updater in updaters:
            if updater.pid is not None:
                updater.kill()
                updater.join(SECONDS)


def _load_once(settings: Settings, topic: str, train: pd.DataFrame) -> None:
    """After the first event the histories go on, and the ones of the training split are old."""
    prepare_topic(AdminClient({"bootstrap.servers": settings.broker}), topic, SECONDS)
    with closing(_group_reader(settings, topic)) as reader:
        if any(_confirmed(reader, topic).values()):
            logger.info("%s has confirmed events, so nothing is loaded again", topic)
            return
    with OnlineStore(settings.store, SECONDS) as store:
        logger.info("%d histories loaded", load_histories(store, train))


def _require_final_histories(settings: Settings, transactions: pd.DataFrame) -> None:
    """A history that changed after its last event gives no wrong row, but the next one would be."""
    histories = final_histories(transactions)
    with OnlineStore(settings.store, SECONDS) as store:
        found = [
            stored.history
            for some in batched(histories, 50)
            for stored in store.read_many([history.card_id for history in some])
        ]
    different = sum(a != b for a, b in zip(histories, found, strict=True))
    if different:
        raise ParityError(f"{different} cards do not have the history of the batch in the store")
    logger.info("%d final histories are equal", len(histories))


def _published(settings: Settings, topic: str) -> list[dict[str, Any]]:
    name = features_topic(topic)
    ends = ends_of(settings.broker, name, SECONDS)
    messages = read_committed(settings.broker, name, ends, SECONDS)
    return [json.loads(message.value() or b"{}") for message in messages]


def run(folder: Path, settings: Settings, topic: str) -> Comparison:
    """Every row of the validation split through the stream, against the batch."""
    checksums = manifest_checksums(folder, (TRAIN, VALIDATION))
    train, validation = (read_split(folder, name, checksums[name]) for name in (TRAIN, VALIDATION))
    _load_once(settings, topic, train)
    sent = replay(folder, VALIDATION, broker=settings.broker, topic=topic)
    logger.info("%d events already there, %d sent", sent.already_there, sent.sent)
    start = time.monotonic()
    _update_all(settings, topic)
    logger.info("The updaters took %.0f seconds", time.monotonic() - start)
    found = compare(
        batch_features(train, validation), _published(settings, topic), settings.tolerance
    )
    if found.is_equal:
        _require_final_histories(settings, pd.concat([train, validation], ignore_index=True))
    return found


@dataclass(frozen=True)
class Latency:
    reads: int
    median_ms: float
    p95_ms: float
    p99_ms: float
    largest_ms: float
    share_over_limit: float


def summarise(seconds: Iterable[float], limit_ms: float) -> Latency:
    times = np.array(list(seconds)) * 1000
    median, p95, p99 = np.percentile(times, [50, 95, 99])
    over = float((times > limit_ms).mean())
    return Latency(
        times.size, float(median), float(p95), float(p99), float(times.max()), share_over_limit=over
    )


def _content(client: redis.Redis, key: bytes) -> dict[bytes, bytes]:
    return cast(dict[bytes, bytes], client.hgetall(key))


def _read_redis(client: redis.Redis, card_id: int, key: bytes) -> CardHistory:
    for value in _content(client, key).values():
        start = value.find(HISTORY_START)
        if start >= 0:
            return decode_history(card_id, value[start:].decode())
    raise ParityError("Redis has no history for a card that Feast knows")


def _redis_keys(client: redis.Redis, cards: Iterable[int]) -> dict[int, bytes]:
    """Found by what they keep, so that this does not depend on how Feast builds its keys."""
    wanted = set(cards)
    keys: dict[int, bytes] = {}
    for key in client.scan_iter(count=1000, _type="hash"):
        for value in _content(client, key).values():
            _, is_history, rest = value.partition(HISTORY_START)
            if is_history and (card := int(rest.partition(b",")[0])) in wanted:
                keys[card] = key
    if keys.keys() != wanted:
        raise ParityError("Redis does not have the history of every card")
    return keys


def _redis(address: str) -> redis.Redis:
    return redis.Redis.from_url(address, socket_timeout=SECONDS, socket_connect_timeout=SECONDS)


def _require_same_histories(settings: Settings, keys: Mapping[int, bytes]) -> None:
    """Otherwise the two times would be of different work."""
    with OnlineStore(settings.store, SECONDS) as store, closing(_redis(settings.redis)) as client:
        for card, key in keys.items():
            if store.read(card).history != _read_redis(client, card, key):
                raise ParityError("Feast and Redis do not give the same history")


_start: Barrier


def _share(barrier: Barrier) -> None:
    """Gives the barrier to a process of the pool, which cannot get it as an argument."""
    global _start
    _start = barrier


def _time(reads: Sequence[Callable[[], object]]) -> list[float]:
    """One read after the other. The first one opens the connection, so it is done before."""
    reads[0]()
    _start.wait(SECONDS)
    times = []
    for read in reads:
        start = time.perf_counter()
        read()
        times.append(time.perf_counter() - start)
    return times


def _time_feast(address: str, reads: Sequence[tuple[int, bytes]]) -> list[float]:
    with OnlineStore(address, SECONDS) as store:
        return _time([partial(store.read, card) for card, _ in reads])


def _time_redis(address: str, reads: Sequence[tuple[int, bytes]]) -> list[float]:
    with closing(_redis(address)) as client:
        return _time([partial(_read_redis, client, card, key) for card, key in reads])


def measure_reads(settings: Settings, cards: Iterable[int]) -> dict[tuple[str, int], Latency]:
    """From the call to a checked history, for each source and number of clients at once."""
    with closing(_redis(settings.redis)) as client:
        keys = _redis_keys(client, cards)
    _require_same_histories(settings, keys)
    pairs = sorted(keys.items())
    order = np.random.default_rng(0).integers(len(pairs), size=settings.latency.reads)
    reads = [pairs[number] for number in order]
    context = multiprocessing.get_context("spawn")
    found = {}
    for clients in settings.latency.clients:
        shares = [reads[number::clients] for number in range(clients)]
        with context.Pool(clients, _share, (context.Barrier(clients),)) as pool:
            for source, timed, address in (
                ("Feast", _time_feast, settings.store),
                ("Redis", _time_redis, settings.redis),
            ):
                # Each client waits for the others, so no process can take two shares.
                times = pool.starmap(timed, [(address, share) for share in shares], chunksize=1)
                found[source, clients] = summarise(
                    (one for some in times for one in some), settings.latency.limit_ms
                )
    return found


def _log_comparison(found: Comparison) -> None:
    logger.info(
        "%d rows, %d missing, %d repeated, %d unknown. %d exactly equal, largest difference %.3g",
        found.rows,
        found.missing,
        found.repeated,
        found.unknown,
        found.exact_rows,
        found.largest_difference,
    )
    for name, count in found.different.items():
        logger.error("%s is different in %d rows", name, count)


def _log_latency(settings: Settings, folder: Path) -> None:
    checksum = manifest_checksums(folder, [VALIDATION])[VALIDATION]
    cards = read_split(folder, VALIDATION, checksum)[CARD_ID].unique().tolist()
    for (source, clients), found in measure_reads(settings, cards).items():
        logger.info(
            "%s, %d at once, %d reads: median %.2f ms, p95 %.2f, p99 %.2f, largest %.2f, "
            "%.2f%% over %g ms",
            source,
            clients,
            found.reads,
            found.median_ms,
            found.p95_ms,
            found.p99_ms,
            found.largest_ms,
            found.share_over_limit * 100,
            settings.latency.limit_ms,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare the online features with the batch")
    parser.add_argument("--splits", type=Path, default=DEFAULT_SPLITS)
    parser.add_argument("--settings", type=Path, default=DEFAULT_SETTINGS)
    parser.add_argument("--topic", default=default_topic(VALIDATION))
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    # The client writes the address of each call.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        settings = load_settings(arguments.settings)
        found = run(arguments.splits, settings, arguments.topic)
        _log_comparison(found)
        if not found.is_equal:
            logger.error("The online features are not the ones of the batch")
            sys.exit(1)
        _log_latency(settings, arguments.splits)
    except (
        EventError,
        KafkaException,
        OnlineStoreError,
        ParityError,
        ReplayError,
        SplitFileError,
        TopicError,
        redis.RedisError,
    ) as error:
        logger.error("%s", error)
        sys.exit(1)


if __name__ == "__main__":
    main()
