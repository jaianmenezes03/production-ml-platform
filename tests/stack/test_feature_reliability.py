"""The whole online path against the batch, and what a caller gets when a part of it fails.

A transaction goes through the broker, the updater, a private copy of Redis and Feast, and the
running service. The rows are made up and the model is small, unless FRAUD_TEST_PACKAGE and
FRAUD_TEST_SPLITS give the folders of a real package and of the real splits. The test split is
never opened.
"""

import json
import logging
import math
import os
import random
import socket
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import numpy as np
import pandas as pd
import pytest
from confluent_kafka import Producer
from test_feature_updates import BROKER, SECONDS, delete, new_topic, run_until
from test_replay import write_split
from test_store_outage import SHARED_PORT, Compose, address, private_copy, wait_until_healthy

from fraud_platform.evaluation.cost import Decision
from fraud_platform.evaluation.thresholds import DecisionThresholds
from fraud_platform.features.history import CardHistory
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.features.online_store import OnlineStore, StoredHistory, load_histories
from fraud_platform.ingestion.splits import TRAIN, VALIDATION, manifest_checksums, read_split
from fraud_platform.registry.package import DESCRIPTION, ModelPackage, read_package
from fraud_platform.serving.contract import parse_request
from fraud_platform.serving.prediction import Predictor
from fraud_platform.streaming.events import encode, events_of
from fraud_platform.streaming.topics import place_of
from fraud_platform.streaming.updater import Updater

pytestmark = pytest.mark.stack

logger = logging.getLogger(__name__)

PACKAGE = "FRAUD_TEST_PACKAGE"
SPLITS = "FRAUD_TEST_SPLITS"
UNIT_TESTS = Path(__file__).parents[1] / "unit"
PATH = "/v1/predictions"
# The parity of ADR-014.
SCORE_TOLERANCE = 1e-6
FEATURE_TOLERANCE = 1e-9
NEW_CARD = 100
TRAIN_ROWS, VALIDATION_ROWS = 1200, 400


@pytest.fixture(scope="module")
def unit() -> Iterator[ModuleType]:
    """The helpers of the unit tests of the API, which may not be part of this run."""
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(UNIT_TESTS)
        yield import_module("test_api")


@dataclass(frozen=True)
class Expected:
    """One request and what the batch gives for it. `earlier` has every id that it may use."""

    body: dict[str, Any]
    inputs: pd.DataFrame
    score: float
    decision: str
    latest: str | None
    earlier: frozenset[str]

    @property
    def card(self) -> int:
        return int(self.body["card_id"])


class Batch:
    """The asked rows after their past, all at once, without any code of the service."""

    def __init__(self, package: ModelPackage, past: pd.DataFrame, asked: pd.DataFrame) -> None:
        joined = pd.concat([past, asked], ignore_index=True)
        self._start = len(past)
        self._ids = joined["trans_num"].to_numpy()
        assert len(set(self._ids)) == len(joined)
        self._cards = joined["card_id"].to_numpy()
        self.asked = asked.reset_index(drop=True)
        self.inputs = build_model_inputs(joined).tail(len(asked)).reset_index(drop=True)
        assert list(self.inputs.columns) == list(package.columns)
        self.scores = scores_of(package, self.inputs)
        limits = DecisionThresholds(review=package.policy.review, decline=package.policy.decline)
        self.decisions = limits.decide(self.scores)
        times = joined.groupby("card_id")["trans_date_trans_time"].shift(1)
        self.latest = times.tail(len(asked)).reset_index(drop=True)

    def expected(self, position: int, owner: int | None = None) -> Expected:
        """`owner` is the card that has a copy of the history, because an id is not a feature."""
        row = self.asked.iloc[position]
        latest = self.latest[position]
        before = self._start + position
        return Expected(
            body={
                "transaction_id": row["trans_num"],
                "card_id": int(row["card_id"]) if owner is None else owner,
                "time": row["trans_date_trans_time"].isoformat(),
                "amount": float(row["amt"]),
                "category": row["category"],
                "latitude": float(row["lat"]),
                "longitude": float(row["long"]),
                "merchant_latitude": float(row["merch_lat"]),
                "merchant_longitude": float(row["merch_long"]),
            },
            inputs=self.inputs.iloc[[position]].reset_index(drop=True),
            score=float(self.scores[position]),
            decision=Decision(self.decisions[position]).name.lower(),
            latest=None if pd.isna(latest) else latest.isoformat(),
            earlier=frozenset(self._ids[:before][self._cards[:before] == row["card_id"]]),
        )


def scores_of(package: ModelPackage, inputs: pd.DataFrame) -> np.ndarray:
    scores: np.ndarray = package.model.predict_proba(inputs)[:, 1]
    assert np.isfinite(scores).all()
    return scores


@dataclass(frozen=True)
class Data:
    folder: Path
    package: ModelPackage
    train: pd.DataFrame
    validation: pd.DataFrame
    batch: Batch

    def positions(self, card: int) -> list[int]:
        return np.flatnonzero(self.validation["card_id"] == card).tolist()

    def first_of_each_card(self) -> list[int]:
        return np.flatnonzero(~self.validation["card_id"].duplicated()).tolist()

    @property
    def is_known(self) -> np.ndarray:
        """If the card of each validation row is also in the training split."""
        return self.validation["card_id"].isin(self.train["card_id"]).to_numpy()

    def busiest(self, chosen: np.ndarray) -> int:
        """The card with the most validation rows among the chosen ones."""
        return int(self.validation["card_id"][chosen].value_counts().index[0])


def made_up_splits(folder: Path) -> Path:
    """There is no test split, so opening it would fail."""
    rows: pd.DataFrame = import_module("training_data").synthetic_transactions()
    rows = rows.head(TRAIN_ROWS + VALIDATION_ROWS)
    start = rows["trans_date_trans_time"].iloc[0]
    # Longer than the longest window, so that old transactions also have to leave a history.
    rows["trans_date_trans_time"] = start + (rows["trans_date_trans_time"] - start) * 2
    # Two transactions of the same card at the same time.
    for column in ("trans_date_trans_time", "card_id"):
        rows.loc[9::10, column] = rows.loc[8::10, column].to_numpy()
    rows.loc[TRAIN_ROWS + 5 :: 40, "card_id"] = NEW_CARD
    manifest: dict[str, object] = {}
    for name, part in ((TRAIN, rows[:TRAIN_ROWS]), (VALIDATION, rows[TRAIN_ROWS:])):
        write_split(folder, part.reset_index(drop=True), name)
        manifest |= json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder


@pytest.fixture(scope="module")
def data(unit: ModuleType, tmp_path_factory: pytest.TempPathFactory) -> Data:
    # Only one of them would be half of a real run and look like a whole one.
    assert (PACKAGE in os.environ) == (SPLITS in os.environ), "Set both variables or none"
    if PACKAGE in os.environ:
        folder, splits = Path(os.environ[PACKAGE]), Path(os.environ[SPLITS])
    else:
        made = tmp_path_factory.mktemp("made-up")
        folder, splits = made / "package", made_up_splits(made / "splits")
        unit.write_small_package(folder)
    digest = json.loads((folder / DESCRIPTION).read_text(encoding="utf-8"))["digest"]
    package = read_package(folder, digest)
    checksums = manifest_checksums(splits, (TRAIN, VALIDATION))
    train, validation = (read_split(splits, name, checksums[name]) for name in (TRAIN, VALIDATION))
    return Data(folder, package, train, validation, Batch(package, train, validation))


def free_port() -> int:
    """Below the ports that systems give to outgoing connections, which could take it while Feast
    is down."""
    while True:
        port = random.SystemRandom().randrange(20000, 30000)
        try:
            with socket.create_server(("127.0.0.1", port)):
                return port
        except OSError:
            continue


@pytest.fixture(scope="module")
def private(data: Data, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Compose]:
    """A copy whose Feast keeps its address when it starts again, with the training histories."""
    with private_copy(tmp_path_factory.mktemp("private"), str(free_port())) as compose:
        with OnlineStore(address(compose), seconds=30) as store:
            assert load_histories(store, data.train) == data.train["card_id"].nunique()
        yield compose


@pytest.fixture
def topic() -> Iterator[str]:
    name = new_topic()
    yield name
    delete(name)


def require_same_features(found: pd.DataFrame, wanted: pd.DataFrame) -> float:
    """The largest difference between two floats, as a share of the one of the batch."""
    assert found.dtypes.to_dict() == wanted.dtypes.to_dict()
    assert list(found.columns) == list(wanted.columns)
    assert len(found) == len(wanted) == 1
    largest = 0.0
    for name in wanted.columns:
        value, expected = found[name].iloc[0], wanted[name].iloc[0]
        if wanted[name].dtype.kind != "f":
            assert value == expected, name
        elif math.isnan(expected):
            assert math.isnan(value), name
        else:
            distance = abs(value - expected)
            assert distance <= FEATURE_TOLERANCE * abs(expected), name
            largest = max(largest, distance / abs(expected) if expected else 0.0)
    return largest


class Service:
    """The running service, and the same history and features that it uses."""

    def __init__(
        self, unit: ModuleType, data: Data, client: httpx.Client, store: OnlineStore
    ) -> None:
        self._unit = unit
        self._package = data.package
        self._predictor = Predictor(data.package)
        self.client = client
        self.store = store
        self.largest_score = self.largest_feature = 0.0
        self.compared = 0

    def ask(self, body: Mapping[str, Any]) -> httpx.Response:
        return self.client.post(PATH, json=body)

    def require_batch(self, expected: Expected) -> StoredHistory:
        """The features, the score and the decision of the batch, from only earlier rows."""
        kept = self.store.read(expected.card)
        response = self.ask(expected.body)
        assert response.status_code == 200, response.text
        # Nothing changed around the answer, so it comes from this history. It also shows that a
        # prediction does not add its own transaction.
        assert self.store.read(expected.card) == kept
        assert {row.transaction_id for row in kept.history.transactions} <= expected.earlier

        request = parse_request(json.dumps(expected.body).encode())
        features = self._predictor.features(request, kept.history)
        feature = require_same_features(features, expected.inputs)
        answer = response.json()
        difference = abs(answer["score"] - expected.score)
        assert difference <= SCORE_TOLERANCE
        assert answer["decision"] == expected.decision
        assert answer["latest_known_transaction"] == expected.latest
        assert answer["card_known"] == (expected.latest is not None)
        policy = self._package.policy
        assert answer["thresholds"] == {"review": policy.review, "decline": policy.decline}
        assert answer["model"]["digest"] == self._package.origin.digest
        self.largest_score = max(self.largest_score, difference)
        self.largest_feature = max(self.largest_feature, feature)
        self.compared += 1
        return kept

    def require_error(self, body: Mapping[str, Any], status: int, code: str) -> None:
        """Checks every field of the answer, so an error with a score would fail."""
        self._unit.assert_error(self.ask(body), status, code)

    def log(self, what: str) -> None:
        logger.info(
            "%s: %d rows, largest difference %.1e in a score and %.1e of a feature",
            *(what, self.compared, self.largest_score, self.largest_feature),
        )


@contextmanager
def serving(unit: ModuleType, data: Data, compose: Compose, **changes: object) -> Iterator[Service]:
    store = address(compose)
    package = data.folder, data.package.origin.digest
    # Many requests come from one caller, and its limit is not what is tested.
    settings = unit.environment(
        package, store, **{"requests_per_second": 100000, "burst": 100000, **changes}
    )
    with unit.running(settings) as client, OnlineStore(store, SECONDS) as reader:
        yield Service(unit, data, client, reader)


@pytest.fixture
def service(unit: ModuleType, data: Data, private: Compose) -> Iterator[Service]:
    with serving(unit, data, private) as found:
        yield found


def copy_cards(data: Data, store: OnlineStore, cards: Sequence[int]) -> dict[int, int]:
    """New cards with the training histories of these ones, so that a test can change them."""
    owners = dict(zip(cards, strangers(len(cards)), strict=True))
    train = data.train[data.train["card_id"].isin(cards)]
    if not train.empty:
        load_histories(store, train.assign(card_id=train["card_id"].map(owners)))
    return owners


def strangers(count: int) -> list[int]:
    return random.SystemRandom().sample(range(10**12, 2**62), count)


class Stream:
    """Sends the validation rows of copied cards, one at a time."""

    def __init__(self, topic: str, data: Data, owners: Mapping[int, int]) -> None:
        self._topic = topic
        self._data = data
        self._owners = owners
        self._producer = Producer({"bootstrap.servers": BROKER})

    def send(self, positions: list[int]) -> None:
        rows = self._data.validation.iloc[positions]
        for event in events_of(rows.assign(card_id=rows["card_id"].map(self._owners))):
            key, partition = place_of(event.card_id)
            self._producer.produce(self._topic, encode(event), key, partition)
        assert self._producer.flush(SECONDS) == 0


@contextmanager
def updating(topic: str, compose: Compose) -> Iterator[Future[None]]:
    """An updater at work. It has stopped when this ends, also when the test fails."""
    stop = threading.Event()
    updater = Updater(topic, broker=BROKER, store=address(compose))
    with ThreadPoolExecutor(1) as pool:
        work = pool.submit(run_until, updater, stop)
        try:
            yield work
        finally:
            stop.set()
    work.result(0)


def wait_until_applied(
    store: OnlineStore, updater: Future[None], card: int, transaction_id: str
) -> None:
    def is_applied() -> bool:
        assert not updater.done(), "the updater stopped"
        rows = store.read(card).history.transactions
        return bool(rows) and rows[-1].transaction_id == transaction_id

    wait_for(is_applied)


def wait_for(condition: Callable[[], bool], seconds: float = 60) -> None:
    limit = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < limit, "it took too long"
        time.sleep(0.005)


def test_first_transaction_of_each_card_is_the_one_of_the_batch(
    service: Service, data: Data
) -> None:
    positions = data.first_of_each_card()
    for position in positions:
        service.require_batch(data.batch.expected(position))
    assert service.compared == data.validation["card_id"].nunique()
    service.log("First transaction of each card")

    # Shows that the scores above could not come from an empty history, or from a zero in the place
    # of a missing value.
    rows = data.validation.iloc[positions]
    alone = Batch(data.package, rows.head(0), rows.assign(card_id=range(len(rows))))
    is_known = data.is_known[positions]
    expected = data.batch.scores[positions]
    changed = np.abs(alone.scores - expected) > SCORE_TOLERANCE
    assert is_known.any()
    assert changed[is_known].any()
    assert not changed[~is_known].any()
    inputs = data.batch.inputs.iloc[positions]
    assert inputs.isna().any(axis=None)
    filled = scores_of(data.package, inputs.fillna(0.0))
    assert (np.abs(filled - expected) > SCORE_TOLERANCE).any()
    logger.info(
        "%d cards, %d new. An empty history would change %d scores, and zeros %d",
        *(len(rows), (~is_known).sum(), changed.sum()),
        (np.abs(filled - expected) > SCORE_TOLERANCE).sum(),
    )


def test_every_transaction_of_a_card_while_an_updater_runs(
    service: Service, data: Data, private: Compose, topic: str
) -> None:
    """Each one is asked before its own event is sent, and after the one before it was applied."""
    rows = data.validation
    is_tied = rows.duplicated(["card_id", "trans_date_trans_time"], keep=False).to_numpy()
    kinds = (~data.is_known, is_tied, data.batch.decisions == Decision.REVIEW)
    cards = list(dict.fromkeys(data.busiest(kind) for kind in kinds))
    positions = np.flatnonzero(rows["card_id"].isin(cards)).tolist()
    # The cases that could be wrong while the usual ones are right.
    assert set(data.batch.decisions[positions]) == set(Decision)
    assert data.batch.inputs.iloc[positions].isna().any(axis=None)
    assert is_tied[positions].any()

    owners = copy_cards(data, service.store, cards)
    previous: dict[int, str] = {}
    with updating(topic, private) as updater:
        stream = Stream(topic, data, owners)
        for position in positions:
            expected = data.batch.expected(position, owners[int(rows["card_id"].iloc[position])])
            if expected.card in previous:
                wait_until_applied(service.store, updater, expected.card, previous[expected.card])
            service.require_batch(expected)
            stream.send([position])
            previous[expected.card] = expected.body["transaction_id"]
    assert service.compared == len(positions) > len(cards)
    service.log(f"{len(cards)} cards with an updater")


@pytest.mark.parametrize(
    ("dependency", "stop", "start"),
    [
        pytest.param("redis", "stop", "start", id="redis-down"),
        pytest.param("redis", "pause", "unpause", id="redis-late"),
        pytest.param("feast", "stop", "start", id="feast-down"),
        pytest.param("feast", "pause", "unpause", id="feast-late"),
    ],
)
def test_store_that_fails_is_an_error_until_it_is_back(
    unit: ModuleType, data: Data, private: Compose, dependency: str, stop: str, start: str
) -> None:
    rows = [data.batch.expected(position) for position in data.first_of_each_card()[:3]]
    # Without the store nobody knows that this card is new, so it cannot have a score either.
    unknown = {**rows[0].body, "card_id": strangers(1)[0]}
    with serving(unit, data, private, store_seconds=2, deadline_seconds=4) as service:
        service.require_batch(rows[0])
        private(stop, dependency)
        try:
            for body in (rows[0].body, unknown, rows[1].body):
                began = time.monotonic()
                service.require_error(body, 503, "store_unavailable")
                waited = time.monotonic() - began
                assert waited < 4
                # A late store uses all of its time. An error at once would be another failure.
                assert stop != "pause" or waited > 1.9
            # Or every pod would leave at once.
            assert service.client.get("/readyz").is_success
        finally:
            private(start, dependency)
            # Also after a failure, or the next tests would fail too.
            wait_until_healthy(private)
        # The first answer after the store is back, and never the late one of another card.
        for row in rows:
            service.require_batch(row)


def test_history_left_behind_shows_its_time_until_the_updater_goes_on(
    service: Service, data: Data, private: Compose, topic: str
) -> None:
    card = data.busiest(data.is_known)
    positions = data.positions(card)[:30]
    applied, later = positions[:2], positions[3:]
    rows = data.validation
    past = pd.concat([data.train[data.train["card_id"] == card], rows.iloc[applied]])
    # The one whose score depends the most on the events that are missing.
    old = {place: Batch(data.package, past, rows.iloc[[place]]) for place in later}
    asked = max(later, key=lambda place: abs(old[place].scores[0] - data.batch.scores[place]))
    assert abs(old[asked].scores[0] - data.batch.scores[asked]) > SCORE_TOLERANCE

    owners = copy_cards(data, service.store, [card])
    behind = old[asked].expected(0, owners[card])
    full = data.batch.expected(asked, owners[card])
    assert behind.latest == rows["trans_date_trans_time"].iloc[applied[-1]].isoformat()
    assert behind.latest != full.latest
    waiting = positions[2 : positions.index(asked)]
    with updating(topic, private) as updater:
        stream = Stream(topic, data, owners)
        stream.send(applied)
        last = str(rows["trans_num"].iloc[applied[-1]])
        wait_until_applied(service.store, updater, owners[card], last)
    stream.send(waiting)
    service.require_batch(behind)
    with updating(topic, private) as updater:
        last = str(rows["trans_num"].iloc[waiting[-1]])
        wait_until_applied(service.store, updater, owners[card], last)
        service.require_batch(full)


def test_unknown_card_has_the_features_of_a_new_one(service: Service, data: Data) -> None:
    position = data.positions(data.busiest(data.is_known))[0]
    stranger = strangers(1)[0]
    row = data.validation.iloc[[position]].assign(card_id=stranger)
    # After the whole training split, as any new card of the batch.
    expected = Batch(data.package, data.train, row).expected(0)
    missing = expected.inputs.columns[expected.inputs.isna().any()]
    assert "card_seconds_since_last" in missing
    assert "card_amount_mean_30d" in missing
    assert expected.latest is None
    assert abs(expected.score - data.batch.scores[position]) > SCORE_TOLERANCE
    kept = service.require_batch(expected)
    # The question did not turn it into a known card.
    assert kept == StoredHistory(CardHistory(stranger), version=0)


def test_transaction_out_of_order_is_a_conflict(
    service: Service, data: Data, private: Compose, topic: str
) -> None:
    card = data.busiest(data.is_known)
    positions = data.positions(card)[:4]
    owners = copy_cards(data, service.store, [card])
    rows = [data.batch.expected(position, owners[card]) for position in positions]
    late, latest, following = rows[1], rows[2], rows[3]
    assert late.body["time"] < latest.body["time"]
    with updating(topic, private) as updater:
        Stream(topic, data, owners).send(positions[:3])
        wait_until_applied(service.store, updater, owners[card], str(latest.body["transaction_id"]))
    # It would need a history without the later one, which is not kept.
    service.require_error(late.body, 409, "history_conflict")
    service.require_error({**late.body, "transaction_id": "never-seen"}, 409, "history_conflict")
    # The same transaction with another value.
    changed = {**latest.body, "amount": latest.body["amount"] + 1}
    service.require_error(changed, 409, "history_conflict")
    # Asked again after its own event, it does not count itself.
    again = service.ask(latest.body)
    assert again.status_code == 200
    assert abs(again.json()["score"] - latest.score) <= SCORE_TOLERANCE
    assert again.json()["decision"] == latest.decision
    service.require_batch(following)


def test_every_connection_busy_is_an_error_until_one_is_free(
    unit: ModuleType, data: Data, private: Compose
) -> None:
    """One connection and two places to wait. The first request ends with the limit of the store,
    the second starts late, the third never starts and the fourth has no place."""
    rows = [data.batch.expected(position) for position in data.first_of_each_card()[:4]]
    limits = {"connections": 1, "waiting": 2, "store_seconds": 1.8, "deadline_seconds": 3}
    with serving(unit, data, private, **limits) as service:
        service.require_batch(rows[0])
        private("pause", "feast")
        try:
            with ThreadPoolExecutor(4) as callers:
                answers = [callers.submit(service.ask, row.body) for row in rows]
                refused = [answer.result(30) for answer in answers]
        finally:
            private("unpause", "feast")
            wait_until_healthy(private)
        codes = ["connections_busy", "prediction_late", "service_full", "store_unavailable"]
        assert sorted(answer.json()["code"] for answer in refused) == codes
        for answer in refused:
            unit.assert_error(answer, 503, answer.json()["code"])
        for row in rows:
            service.require_batch(row)


def test_the_private_copy_is_not_the_shared_one(private: Compose) -> None:
    """Everything above stops services and writes made-up histories."""
    assert not address(private).endswith(f":{SHARED_PORT}")
    assert "fraud-platform" not in private("ps", "--format", "{{.Name}}")
