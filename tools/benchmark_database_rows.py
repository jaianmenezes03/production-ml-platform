"""The rows of the benchmark of the databases, made from the training split.

There are up to eight copies of it, each one with new ids, new cards and later times. Amounts and
positions change a little, because exact copies would compress too well. The scores are made up from
the label and say nothing about a model. The same seed always gives the same rows.
"""

import hashlib
import io
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from importlib import import_module
from typing import Any

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from fraud_platform.features.geography import build_geography
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.features.schema import (
    AMOUNT,
    CARD_ID,
    CATEGORY,
    IS_FRAUD,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
    TRANSACTION_TIME,
)

# It comes without types.
pa, csv = import_module("pyarrow"), import_module("pyarrow.csv")
WINDOWS = ("1h", "1d", "7d", "30d")
FEATURES = (
    AMOUNT,
    CATEGORY,
    *(
        f"card_{name}_{window}"
        for window in WINDOWS
        for name in ("count", "amount_sum", "amount_mean")
    ),
    "card_seconds_since_last",
    "distance_to_merchant_km",
    "hour_of_day",
)
TABLES = ("predictions", "transactions", "batch_features", "labels")
# Whole weeks keep the hour and the day of the week. The first copy starts in January of 2021.
FIRST_WEEKS = 105
MODEL = "fraud-model"
DIGESTS = ("1" * 64, "2" * 64)
THRESHOLDS = (0.3, 0.8)
# The normal load of ADR-014 gives the times of arrival.
EVENTS_PER_SECOND = 50
# How many events a process of the service sends, and after how many of them one is lost.
PROCESS_EVENTS, LOST_EVERY = 200_000, 9_973
# The share of the rows of the batch that are different from the service.
SKEWED = 0.005
# The label policy of the plan, as days and the share of the frauds confirmed by then.
DELAY_DAYS, CONFIRMED = (0.0, 7.0, 30.0, 60.0), (0.0, 0.5, 0.95, 1.0)
LATE_LABELS, WITHDRAWN = 0.1, 0.02
# One stream of random numbers for each use, so that none depends on the order of the others.
CARDS, EVENTS, PROCESSES, LABELS, LIVE, PARAMETERS = range(6)
LIVE_PROCESS = 2**32 - 1
WEEK = np.timedelta64(7, "D")
Array = NDArray[Any]


@dataclass(frozen=True)
class Batch:
    """The rows of each table as CSV without a header, which both databases read."""

    content: dict[str, bytes]
    rows: dict[str, int]
    columns: dict[str, list[str]]


def unique_ids(random: np.random.Generator, count: int) -> list[str]:
    text = random.bytes(16 * count).hex()
    return [text[start : start + 32] for start in range(0, len(text), 32)]


def as_csv(columns: dict[str, Any]) -> bytes:
    """NaN and NaT become an empty value, which is null for both databases."""
    table = pa.table({name: pa.array(found, from_pandas=True) for name, found in columns.items()})
    target = io.BytesIO()
    csv.write_csv(table, target, csv.WriteOptions(include_header=False))
    return target.getvalue()


def seconds(values: Array) -> Array:
    return (values * 1e6).astype("timedelta64[us]")


class Rows:
    """The rows of one size. Read `batches` to the end once before anything else."""

    def __init__(
        self,
        source: pd.DataFrame,
        size: int,
        seed: int,
        as_of: datetime,
        *,
        batch_rows: int,
        repeated_share: float,
    ) -> None:
        if size < 1 or source.empty:
            raise ValueError("The benchmark needs at least one row")
        if not source[TRANSACTION_TIME].is_monotonic_increasing:
            raise ValueError("The rows have to be in the order of their times")
        self.size = size
        self.as_of = as_of
        self._seed = seed
        self._batch_rows = batch_rows
        self._repeated_share = repeated_share
        self._source = source.reset_index(drop=True)
        self._features = build_model_inputs(self._source)
        self._choose()
        self._frauds: list[tuple[list[str], Array]] = []
        # A few of what exists, for the queries about one transaction or one card.
        self._known: list[tuple[str, int]] = []
        self._pending: dict[str, Any] = {}
        self.checksum = ""

    def _random(self, *stream: int) -> np.random.Generator:
        return np.random.default_rng([self._seed, *stream])

    def _choose(self) -> None:
        """Whole cards until there are enough rows, so a larger size has more cards and not years.

        A smaller size is a part of the larger ones, except for the last card, which is cut.
        """
        cards, positions = np.unique(self._source[CARD_ID].to_numpy(), return_inverse=True)
        by_card = np.argsort(positions, kind="stable")
        limits = np.searchsorted(positions[by_card], np.arange(len(cards) + 1))
        self._card = positions
        copies = -(-self.size // len(self._source))
        chosen: list[Array] = []
        for copy in range(copies):
            order = self._random(CARDS, copy).permutation(len(cards))
            rows = np.concatenate([by_card[limits[card] : limits[card + 1]] for card in order])
            chosen.append(rows[: self.size - copy * len(self._source)])
        index = np.concatenate(chosen)
        copy_of = np.repeat(np.arange(copies), [len(rows) for rows in chosen])
        times = self._shifted(index, copy_of)
        order = np.argsort(times, kind="stable")
        self._index, self._copy, self._times = index[order], copy_of[order], times[order]
        self.first, self.last = self._times[0], self._times[-1]
        # From here on the second version of the model decides.
        self.changed = self._times[2 * self.size // 3]
        # Of each card in each copy.
        many = (copies, len(cards))
        random = self._random(CARDS, copies, 1)
        self._names = random.permutation(copies * len(cards)).reshape(many) + 1
        self._factor = random.uniform(0.9, 1.1, many)
        self._moved = random.uniform(-0.5, 0.5, (*many, 2)).round(4)

    def _shifted(self, index: Array, copy: Array) -> Array:
        times = self._source[TRANSACTION_TIME].to_numpy().astype("datetime64[us]")
        found: Array = times[index] + (FIRST_WEEKS + copy) * WEEK
        return found

    def _arrivals(self, count: int, last: datetime) -> Array:
        """In milliseconds, as ClickHouse keeps them."""
        before = np.arange(count - 1, -1, -1) * 1000 // EVENTS_PER_SECOND
        found: Array = (np.datetime64(last, "ms") - before.astype("timedelta64[ms]")).astype(
            "datetime64[us]"
        )
        return found

    def _events(
        self,
        random: np.random.Generator,
        index: Array,
        copy: Array,
        times: Array,
        arrived: Array,
        process: list[str],
        sequence: Array,
    ) -> tuple[dict[str, dict[str, Any]], list[str], Array]:
        """The columns of three tables, in their order, with the ids and which ones are frauds."""
        count = len(index)
        source = self._source.iloc[index]
        card = self._card[index]
        factor = self._factor[copy, card]
        transactions = unique_ids(random, count)
        cards = self._names[copy, card]
        sent = arrived - seconds(random.lognormal(-1.6, 0.8, count))
        moved = self._moved[copy, card]
        near = random.uniform(-0.01, 0.01, (count, 2))
        places = pd.DataFrame(
            {
                LATITUDE: (source[LATITUDE].to_numpy() + moved[:, 0]).round(4),
                LONGITUDE: (source[LONGITUDE].to_numpy() + moved[:, 1]).round(4),
                MERCHANT_LATITUDE: source[MERCHANT_LATITUDE].to_numpy() + moved[:, 0] + near[:, 0],
                MERCHANT_LONGITUDE: source[MERCHANT_LONGITUDE].to_numpy()
                + moved[:, 1]
                + near[:, 1],
            }
        ).round(6)
        amounts = source[AMOUNT].to_numpy() * factor * random.uniform(0.98, 1.02, count)
        features = self._changed_features(index, factor)
        features[AMOUNT] = np.maximum(amounts.round(2), 0.01)
        features["distance_to_merchant_km"] = build_geography(places).to_numpy()[:, 0]
        frauds = source[IS_FRAUD].to_numpy() == 1
        scores = np.where(frauds, random.beta(4, 1, count), random.beta(0.3, 12, count))
        version = np.where(times >= self.changed, 2, 1)
        since = features["card_seconds_since_last"]
        latest = np.full(count, np.datetime64("NaT", "us"), dtype="datetime64[us]")
        has_past = ~np.isnan(since)
        latest[has_past] = times[has_past] - seconds(since[has_past])
        predictions = {
            "version": np.ones(count, dtype=int),
            "request_id": unique_ids(random, count),
            "occurred_at": times,
            "sent_at": sent,
            "producer": ["fraud-api"] * count,
            "process_id": process,
            "sequence": sequence,
            "transaction_id": transactions,
            "card_id": cards,
            "score": scores,
            "decision": np.array(["approve", "review", "decline"], dtype=object)[
                np.digitize(scores, THRESHOLDS)
            ],
            "review_threshold": np.full(count, THRESHOLDS[0]),
            "decline_threshold": np.full(count, THRESHOLDS[1]),
            "model_name": [MODEL] * count,
            "model_version": version,
            "model_digest": np.array(DIGESTS, dtype=object)[version - 1],
            "latest_known_transaction": latest,
            "arrived_at": arrived,
            **features,
        }
        columns: dict[str, dict[str, Any]] = {
            "predictions": predictions,
            "transactions": {
                "trans_num": transactions,
                CARD_ID: cards,
                TRANSACTION_TIME: times,
                AMOUNT: features[AMOUNT],
                CATEGORY: features[CATEGORY],
                **{str(name): found.to_numpy() for name, found in places.items()},
                "version": np.full(count, 2),
                "sent_at": sent,
                "producer": ["replay"] * count,
                "arrived_at": arrived,
            },
            "batch_features": {
                "transaction_id": transactions,
                "occurred_at": times,
                **self._skewed(random, features),
            },
        }
        return columns, transactions, frauds

    def _changed_features(self, index: Array, factor: Array) -> dict[str, Array]:
        """The past of a card with every amount multiplied by the same factor."""
        found = self._features.iloc[index]
        features = {name: found[name].to_numpy() for name in FEATURES}
        for window in WINDOWS:
            count = features[f"card_count_{window}"]
            total = (features[f"card_amount_sum_{window}"] * factor).round(2)
            features[f"card_amount_sum_{window}"] = total
            mean = np.full(len(index), np.nan)
            features[f"card_amount_mean_{window}"] = np.divide(
                total, count, out=mean, where=count > 0
            )
        return features

    def _skewed(self, random: np.random.Generator, features: dict[str, Array]) -> dict[str, Array]:
        """An updater that was late, in a few rows. The service did not see one transaction."""
        is_late = random.random(len(features[AMOUNT])) < SKEWED
        more = {"card_count_1h": 1, "card_count_1d": 1, "card_amount_sum_1d": 10.0}
        return features | {name: features[name] + is_late * by for name, by in more.items()}

    def batches(self) -> Iterator[Batch]:
        """Every row in the order of arrival. Some come again in the next batch."""
        digest = hashlib.sha256()
        self._frauds, self._known = [], []
        arrivals = self._arrivals(self.size, self.as_of)
        again: dict[str, dict[str, Any]] = {}
        for number, start in enumerate(range(0, self.size, self._batch_rows)):
            part = slice(start, min(start + self._batch_rows, self.size))
            random = self._random(EVENTS, number)
            position = np.arange(part.start, part.stop)
            in_process = position % PROCESS_EVENTS
            names = {
                process: unique_ids(self._random(PROCESSES, int(process)), 1)[0]
                for process in np.unique(position // PROCESS_EVENTS)
            }
            columns, ids, frauds = self._events(
                random,
                self._index[part],
                self._copy[part],
                self._times[part],
                arrivals[part],
                [names[process] for process in position // PROCESS_EVENTS],
                in_process + in_process // LOST_EVERY + 1,
            )
            self._frauds.append(
                ([ids[one] for one in np.flatnonzero(frauds)], self._times[part][frauds])
            )
            one = int(random.integers(len(ids)))
            self._known.append((ids[one], int(columns["predictions"]["card_id"][one])))
            sent = {name: joined(again.get(name), found) for name, found in columns.items()}
            chosen = np.flatnonzero(random.random(len(ids)) < self._repeated_share)
            again = {
                name: {key: np.asarray(values)[chosen] for key, values in columns[name].items()}
                for name in ("predictions", "transactions")
            }
            batch = as_batch(sent)
            for content in batch.content.values():
                digest.update(content)
            yield batch
        labels = as_batch({"labels": self._labels()})
        digest.update(labels.content["labels"])
        self.checksum = digest.hexdigest()
        yield labels

    def _labels(self) -> dict[str, Any]:
        """The labels that are known at the end of the period. The others wait for `live`."""
        ids = np.array([one for names, _ in self._frauds for one in names], dtype=object)
        times = np.concatenate([found for _, found in self._frauds])
        random = self._random(LABELS)
        count = len(ids)
        days = np.interp(random.random(count), CONFIRMED, DELAY_DAYS)
        occurred = times + seconds(days * 86_400)
        late = np.where(random.random(count) < LATE_LABELS, random.uniform(0, 3, count), 0)
        known = occurred + seconds(late * 86_400)
        back = np.flatnonzero(random.random(count) < WITHDRAWN)
        taken = known[back] + seconds(random.uniform(1, 10, len(back)) * 86_400)
        columns: dict[str, Any] = {
            "transaction_id": np.concatenate([ids, ids[back]]),
            "revision": np.concatenate([np.ones(count, dtype=int), np.full(len(back), 2)]),
            "occurred_at": np.concatenate([occurred, taken]),
            "known_at": np.concatenate([known, taken]),
            "status": np.array(["confirmed_fraud"] * count + ["withdrawn"] * len(back), object),
        }
        order = np.argsort(columns["known_at"], kind="stable")
        columns = {name: found[order] for name, found in columns.items()}
        is_known = columns["known_at"] <= self.last
        self._pending = {name: found[~is_known] for name, found in columns.items()}
        if is_known.all():
            # A small size can have none that waits, so the known ones are confirmed again.
            self._pending = columns | {"revision": columns["revision"] + 2}
        arrived = self._arrivals(int(is_known.sum()), self.as_of)
        return as_labels({name: found[is_known] for name, found in columns.items()}, arrived)

    def live(self, number: int, count: int, span: float, labels: int) -> Batch:
        """What arrives in one batch, after everything that `batches` gave.

        Any number gives a batch, so the queries can take as long as they need.
        """
        random = self._random(LIVE, number)
        chosen = random.integers(self.size, size=count)
        start = self.last + seconds(np.array(number * span))
        times = start + seconds(np.sort(random.uniform(0, span, count)))
        arrived = self._arrivals(count, self.as_of + timedelta(seconds=(number + 1) * span))
        process = unique_ids(self._random(PROCESSES, LIVE_PROCESS), 1) * count
        sequence = number * count + np.arange(count) + 1
        columns, _, _ = self._events(
            random, self._index[chosen], self._copy[chosen], times, arrived, process, sequence
        )
        waiting = len(self._pending["transaction_id"])
        # When none waits any more, the first ones are confirmed again with a new revision.
        turns = number * labels + np.arange(labels if waiting else 0)
        place, turn = (turns % waiting, turns // waiting) if waiting else (turns, turns)
        found = {name: values[place] for name, values in self._pending.items()}
        found["revision"] = found["revision"] + 2 * turn
        return as_batch(
            {**columns, "labels": as_labels(found, self._arrivals(len(place), self.as_of))}
        )

    def parameters(self, count: int) -> list[dict[str, Any]]:
        """What each query asks for. The same list goes to both databases."""
        if not self.checksum:
            raise ValueError("Read all the batches first")
        random = self._random(PARAMETERS)
        found = []
        for _ in range(count):
            transaction, _ = self._known[int(random.integers(len(self._known)))]
            _, card = self._known[int(random.integers(len(self._known)))]
            week, month = (self._period(random, days) for days in (7, 30))
            found.append(
                {
                    "week": week,
                    "month": month,
                    "known": month["end"] + timedelta(days=int(random.integers(0, 31))),
                    "transaction": transaction,
                    "card": card,
                    "since": self.as_of - timedelta(hours=1),
                }
            )
        # Most transactions have no label, so one that has it is always there.
        ids = next((names for names, _ in self._frauds if names), None)
        if ids:
            found[0]["transaction"] = ids[0]
        return found

    def _period(self, random: np.random.Generator, days: int) -> dict[str, Any]:
        first, last = (
            found.astype("datetime64[D]").astype(datetime) for found in (self.first, self.last)
        )
        room = max((last - first).days + 1 - days, 0)
        day = first + timedelta(days=int(random.integers(0, room + 1)))
        start = datetime(day.year, day.month, day.day)
        version = 2 if np.datetime64(start, "us") >= self.changed else 1
        return {"start": start, "end": start + timedelta(days=days), "version": version}

    def edges(self) -> dict[str, list[float]]:
        """The tenths of each number in the training split, for the distributions."""
        numbers = self._features.drop(columns=[CATEGORY])
        tenths = numbers.quantile(np.arange(1, 10) / 10)
        return {str(name): sorted({float(one) for one in tenths[name]}) for name in numbers}


def joined(first: dict[str, Any] | None, second: dict[str, Any]) -> dict[str, Any]:
    if first is None:
        return second
    return {name: np.concatenate([first[name], np.asarray(second[name])]) for name in second}


def as_batch(tables: dict[str, dict[str, Any]]) -> Batch:
    return Batch(
        {name: as_csv(columns) for name, columns in tables.items()},
        {name: len(next(iter(columns.values()))) for name, columns in tables.items()},
        {name: list(columns) for name, columns in tables.items()},
    )


def as_labels(found: dict[str, Any], arrived: Array) -> dict[str, Any]:
    count = len(arrived)
    return {
        "version": np.ones(count, dtype=int),
        "transaction_id": found["transaction_id"],
        "revision": found["revision"],
        "occurred_at": found["occurred_at"],
        "known_at": found["known_at"],
        "sent_at": arrived - np.timedelta64(200, "ms"),
        "producer": ["labels"] * count,
        "status": found["status"],
        "arrived_at": arrived,
    }
