"""The online store against a small server that answers as Feast 0.69.0 does, and against the real
one in the tests marked `stack`."""

import json
import random
import socket
import threading
import time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import httpx
import numpy as np
import pandas as pd
import pytest

from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.online_store import (
    OnlineStore,
    OnlineStoreError,
    StoredHistory,
    load_histories,
)
from fraud_platform.features.schema import AMOUNT, CARD_ID, TRANSACTION_ID, TRANSACTION_TIME

pytestmark = pytest.mark.filterwarnings("error")

NOW = datetime(2019, 6, 1, 12)
CARD = 5
SECONDS = 5.0
NEVER = "1970-01-01T00:00:00Z"
FIRST = "1970-01-01T00:00:01Z"
MARKER = "secretvalue"
Edit = Callable[[dict[str, Any]], object]


class FakeFeast(ThreadingHTTPServer):
    """Keeps a value and its time for each card, and drops a write that is not newer in silence."""

    daemon_threads = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.rows: dict[int, tuple[str, str]] = {}
        self.calls: list[tuple[str, Any]] = []
        self.status = 200
        # Changes the answer to a read, to break it in one place.
        self.edit: Edit = lambda body: body
        # Runs before a write, as another writer would.
        self.before_write: Callable[[], object] = lambda: None

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    @property
    def writes(self) -> int:
        return sum(path == "/write-to-online-store" for path, _ in self.calls)

    def write(self, card: int, value: str, at: str) -> None:
        if card not in self.rows or parsed(at) > parsed(self.rows[card][1]):
            self.rows[card] = (value, at)

    def answer(self, path: str, request: dict[str, Any]) -> object:
        self.calls.append((path, request))
        if path == "/write-to-online-store":
            assert request["feature_view_name"] == "card_history"
            self.before_write()
            frame = request["df"]
            for row in zip(
                frame["card_id"], frame["history"], frame["event_timestamp"], strict=True
            ):
                self.write(*row)
            return None
        assert path == "/get-online-features"
        assert request["features"] == ["card_history:history"]
        cards = request["entities"]["card_id"]
        found = [self.rows.get(card, (None, NEVER)) for card in cards]
        present = ["PRESENT"] * len(cards)
        return self.edit(
            {
                "results": [
                    {
                        "values": cards,
                        "statuses": present,
                        "event_timestamps": [NEVER for _ in cards],
                    },
                    {
                        "values": [value for value, _ in found],
                        "statuses": list(present),
                        "event_timestamps": [at for _, at in found],
                    },
                ],
                "metadata": {"feature_names": ["card_id", "history"]},
            }
        )


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: FakeFeast

    def do_POST(self) -> None:
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        answer = self.server.answer(self.path, request)
        body = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        self.send_response(self.server.status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        """The test output stays clean."""


def parsed(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


@pytest.fixture
def feast() -> Iterator[FakeFeast]:
    with FakeFeast() as server:
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        yield server
        server.shutdown()


@pytest.fixture
def store(feast: FakeFeast) -> Iterator[OnlineStore]:
    with OnlineStore(feast.address, SECONDS) as opened:
        yield opened


def event(name: str, at: datetime = NOW, amount: float = 1.0, card: int = CARD) -> CardTransaction:
    return CardTransaction(transaction_id=name, card_id=card, time=at, amount=amount)


def history(*events: CardTransaction) -> CardHistory:
    kept = CardHistory(events[0].card_id)
    for transaction in events:
        kept = kept.add(transaction)
    return kept


def encoded(*rows: list[Any], card: object = CARD) -> str:
    """The format written by hand, so the tests do not depend on the code that writes it."""
    return json.dumps({"card_id": card, "transactions": list(rows)}, separators=(",", ":"))


GOOD = ["a", "2019-06-01T12:00:00", 1.5]


def test_a_new_card_gives_an_empty_history(store: OnlineStore) -> None:
    assert store.read(CARD) == StoredHistory(CardHistory(CARD), version=0)


def test_the_stored_format_does_not_change(store: OnlineStore, feast: FakeFeast) -> None:
    """Histories already in the store have to stay readable."""
    saved = store.save(store.read(CARD), history(event("a", NOW, 1.5)))
    assert saved.version == 1
    assert feast.rows == {CARD: (encoded(GOOD), FIRST)}
    assert store.read(CARD) == saved


def test_floats_and_times_come_back_exactly(store: OnlineStore) -> None:
    amounts = [0.1 + 0.2, 5e-324, 1.7976931348623157e308, float(np.float32(4.97)), 1e16, 1.0]
    events = [
        event(f'é\ud800"{number}', NOW + timedelta(microseconds=number), amount)
        for number, amount in enumerate(amounts)
    ]
    kept = history(*events)
    store.save(store.read(CARD), kept)
    found = store.read(CARD).history
    assert [row.amount.hex() for row in found.transactions] == [amount.hex() for amount in amounts]
    assert found == kept


def test_two_transactions_at_the_same_time_are_both_kept(store: OnlineStore) -> None:
    first = store.save(store.read(CARD), history(event("a")))
    store.save(first, first.history.add(event("b")))
    found = store.read(CARD)
    assert [kept.transaction_id for kept in found.history.transactions] == ["a", "b"]
    assert found.version == 2


def test_an_equal_history_is_not_written_again(store: OnlineStore, feast: FakeFeast) -> None:
    first = store.save(store.read(CARD), history(event("a")))
    assert store.save(first, first.history.add(event("a"))) == first
    assert feast.writes == 1


@pytest.mark.parametrize("version", [0, 1])
def test_a_history_that_was_changed_by_another_writer_is_refused(
    store: OnlineStore, feast: FakeFeast, version: int
) -> None:
    """The other writer comes between the read and the write, so Feast drops the write."""
    before = store.read(CARD)
    if version:
        before = store.save(before, history(event("a")))
    other = encoded(["other", "2019-06-01T12:00:00", 1.0])
    feast.before_write = lambda: feast.write(CARD, other, f"1970-01-01T00:00:0{version + 1}Z")
    with pytest.raises(OnlineStoreError, match="not kept"):
        store.save(before, before.history.add(event("mine")))
    assert feast.rows[CARD][0] == other


def test_an_old_reading_cannot_overwrite(store: OnlineStore) -> None:
    before = store.read(CARD)
    store.save(store.save(before, history(event("a"))), history(event("a"), event("b")))
    # The same history at another version is not this write either.
    for late in (history(event("c")), history(event("a"), event("b"))):
        with pytest.raises(OnlineStoreError, match="not kept"):
            store.save(before, late)
    assert store.read(CARD).version == 2


def test_the_same_write_twice_is_accepted(store: OnlineStore) -> None:
    """After a call that failed late the write may be there already. The result is the same."""
    before = store.read(CARD)
    first = store.save(before, history(event("a")))
    assert store.save(before, history(event("a"))) == first


def test_a_write_that_arrives_after_its_error_can_be_repeated(feast: FakeFeast) -> None:
    """Feast holds a write while Redis is down and makes it later, when nobody waits for it."""
    release = threading.Event()
    wanted = history(event("a"))
    with OnlineStore(feast.address, 0.3) as store:
        before = store.read(CARD)
        feast.before_write = lambda: release.wait(SECONDS)
        with pytest.raises(OnlineStoreError, match="seconds"):
            store.save(before, wanted)
        assert store.read(CARD) == before
    release.set()
    with OnlineStore(feast.address, SECONDS) as store:
        assert store.save(before, wanted) == StoredHistory(wanted, 1)


def test_a_history_of_another_card_is_not_saved(store: OnlineStore, feast: FakeFeast) -> None:
    with pytest.raises(ValueError, match="another card"):
        store.save(store.read(CARD), history(event("a", card=6)))
    assert not feast.writes


def test_a_history_is_never_emptied(store: OnlineStore, feast: FakeFeast) -> None:
    before = store.save(store.read(CARD), history(event("a")))
    with pytest.raises(ValueError, match="empty"):
        store.save(before, CardHistory(CARD))
    assert feast.writes == 1


@pytest.mark.parametrize("card", [None, True, 5.0, "5", np.int64(5)])
def test_a_card_that_is_not_a_whole_number_is_refused(
    store: OnlineStore, feast: FakeFeast, card: int
) -> None:
    with pytest.raises(ValueError, match="whole number"):
        store.read(card)
    assert not feast.calls


@pytest.mark.parametrize("version", [-1, True, 1.0, None])
def test_a_version_has_to_be_a_count(version: int) -> None:
    with pytest.raises(ValueError, match="version"):
        StoredHistory(history(event("a")), version)


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf")])
def test_a_time_limit_is_required(seconds: float) -> None:
    with pytest.raises(ValueError, match="time limit"):
        OnlineStore("http://127.0.0.1:1", seconds)


def shown(error: BaseException) -> str:
    return "".join(traceback.format_exception(error))


BAD_VALUES = {
    "not text": 5,
    "not json": MARKER,
    "empty text": "",
    "deep": "[" * 100_000,
    "no transactions": encoded(),
    "another card": encoded(GOOD, card=6),
    "card as text": encoded(GOOD, card="5"),
    "missing part": json.dumps({"card_id": CARD}),
    "extra part": encoded(GOOD)[:-1] + ',"more":1}',
    "repeated part": '{"card_id":6,' + encoded(GOOD)[1:],
    "text after the end": encoded(GOOD) + " ",
    "a list": json.dumps([CARD, [GOOD]]),
    "short row": encoded(["a", "2019-06-01T12:00:00"]),
    "long row": encoded([*GOOD, 1]),
    "null row": '{"card_id":5,"transactions":[null]}',
    "null name": encoded([None, *GOOD[1:]]),
    "null time": encoded(["a", None, 1.5]),
    "null amount": encoded([*GOOD[:2], None]),
    "NaN amount": encoded([*GOOD[:2], float("nan")]),
    "infinite amount": encoded([*GOOD[:2], float("inf")]),
    "amount as text": encoded([*GOOD[:2], "1.5"]),
    "whole amount": encoded([*GOOD[:2], 1]),
    "negative amount": encoded([*GOOD[:2], -1.5]),
    "time zone": encoded(["a", "2019-06-01T12:00:00Z", 1.5]),
    "another spelling of the time": encoded(["a", "2019-06-01 12:00:00", 1.5]),
    "not a time": encoded(["a", MARKER, 1.5]),
    "repeated transaction": encoded(GOOD, GOOD),
    "wrong order": encoded(["b", "2019-06-01T12:00:01", 1.5], GOOD),
}


@pytest.mark.parametrize("value", BAD_VALUES.values(), ids=list(BAD_VALUES))
def test_a_damaged_history_is_refused(store: OnlineStore, feast: FakeFeast, value: str) -> None:
    feast.rows[CARD] = (value, FIRST)
    with pytest.raises(OnlineStoreError) as caught:
        store.read(CARD)
    assert MARKER not in shown(caught.value)


def put(*path: str | int, value: object) -> Edit:
    """Replaces one place of the answer."""

    def edit(body: dict[str, Any]) -> object:
        place: Any = body
        for step in path[:-1]:
            place = place[step]
        place[path[-1]] = value
        return body

    return edit


HISTORY = ("results", 1)
BAD_ANSWERS: dict[str, Edit] = {
    "null": lambda body: None,
    "not json": lambda body: MARKER.encode(),
    "not utf-8": lambda body: b"\xff",
    "nothing": lambda body: b"",
    "a list": lambda body: [body],
    "no results": lambda body: {"metadata": body["metadata"]},
    "no names": lambda body: {"results": body["results"]},
    "one result": lambda body: {**body, "results": body["results"][1:]},
    "three results": lambda body: {**body, "results": [*body["results"], body["results"][1]]},
    "another feature": put("metadata", "feature_names", value=["card_id", "value"]),
    "features the other way round": put("metadata", "feature_names", value=["history", "card_id"]),
    "another card": put("results", 0, "values", value=[6]),
    "two cards": put("results", 0, "values", value=[CARD, 6]),
    "no value": put(*HISTORY, "values", value=[]),
    "two values": put(*HISTORY, "values", value=[encoded(GOOD)] * 2),
    "no status": put(*HISTORY, "statuses", value=[]),
    "another status": put(*HISTORY, "statuses", value=["NOT_FOUND"]),
    "expired": put(*HISTORY, "statuses", value=["OUTSIDE_MAX_AGE"]),
    "no time": put(*HISTORY, "event_timestamps", value=[]),
    "null time": put(*HISTORY, "event_timestamps", value=[None]),
    "value never written": put(*HISTORY, "event_timestamps", value=[NEVER]),
    "part of a second": put(*HISTORY, "event_timestamps", value=["1970-01-01T00:00:01.5Z"]),
    "before 1970": put(*HISTORY, "event_timestamps", value=["1969-12-31T23:59:59Z"]),
    "another spelling": put(*HISTORY, "event_timestamps", value=["1970-1-1T0:0:1Z"]),
    "no time zone": put(*HISTORY, "event_timestamps", value=["1970-01-01T00:00:01"]),
    "null value with a time": put(*HISTORY, "values", value=[None]),
}


@pytest.mark.parametrize("edit", BAD_ANSWERS.values(), ids=list(BAD_ANSWERS))
def test_a_broken_answer_is_refused(store: OnlineStore, feast: FakeFeast, edit: Edit) -> None:
    feast.rows[CARD] = (encoded(GOOD), FIRST)
    assert store.read(CARD).version == 1
    feast.edit = edit
    with pytest.raises(OnlineStoreError) as caught:
        store.read(CARD)
    assert MARKER not in shown(caught.value)


@pytest.mark.parametrize(
    "edit",
    [
        put(*HISTORY, "statuses", value=["NOT_FOUND"]),
        put(*HISTORY, "statuses", value=["NULL_VALUE"]),
        put(*HISTORY, "event_timestamps", value=["1970-01-01T00:00:00.000001Z"]),
        put(*HISTORY, "event_timestamps", value=[""]),
        put("results", 0, "values", value=[6]),
    ],
)
def test_only_the_exact_answer_is_a_new_card(
    store: OnlineStore, feast: FakeFeast, edit: Edit
) -> None:
    feast.edit = edit
    with pytest.raises(OnlineStoreError):
        store.read(CARD)


@pytest.mark.parametrize("status", [201, 204, 302, 404, 422, 500, 503])
def test_an_error_status_is_refused_without_its_text(
    store: OnlineStore, feast: FakeFeast, status: int
) -> None:
    """The errors of Feast repeat the values that it was given."""
    feast.status = status
    if status != 204:
        feast.edit = lambda body: MARKER
    else:
        feast.edit = lambda body: b""
    with pytest.raises(OnlineStoreError, match=str(status)) as caught:
        store.read(CARD)
    assert MARKER not in shown(caught.value)
    assert len(feast.calls) == 1


def test_a_write_that_fails_is_an_error(store: OnlineStore, feast: FakeFeast) -> None:
    before = store.read(CARD)
    feast.status = 500
    with pytest.raises(OnlineStoreError, match="500"):
        store.save(before, history(event("a")))
    assert feast.writes == 1


@contextmanager
def raw_server(answer: Callable[[socket.socket, threading.Event], None]) -> Iterator[str]:
    """A server below HTTP, to be slow in ways that a normal one cannot."""
    stopped = threading.Event()

    def serve() -> None:
        connection, _ = listener.accept()
        with connection:
            connection.recv(65536)
            try:
                answer(connection, stopped)
            except OSError:
                return

    with socket.create_server(("127.0.0.1", 0)) as listener:
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        stopped.set()
        thread.join(SECONDS)
        assert not thread.is_alive()


def silent(connection: socket.socket, stopped: threading.Event) -> None:
    stopped.wait(SECONDS)


def trickle(start: bytes) -> Callable[[socket.socket, threading.Event], None]:
    def answer(connection: socket.socket, stopped: threading.Event) -> None:
        connection.sendall(start)
        deadline = time.monotonic() + SECONDS
        while time.monotonic() < deadline and not stopped.wait(0.02):
            connection.sendall(b"a")

    return answer


@pytest.mark.parametrize(
    "answer",
    [
        silent,
        trickle(b"HTTP/1.1 200 OK\r\nX-Slow: "),
        trickle(b"HTTP/1.1 200 OK\r\nContent-Length: 100000\r\n\r\n"),
    ],
    ids=["silent", "slow headers", "slow body"],
)
def test_the_time_limit_holds_for_the_whole_call(
    answer: Callable[[socket.socket, threading.Event], None],
) -> None:
    with raw_server(answer) as address, OnlineStore(address, 0.3) as store:
        start = time.monotonic()
        with pytest.raises(OnlineStoreError, match=r"0\.3 seconds"):
            store.read(CARD)
        assert time.monotonic() - start < SECONDS / 2


@pytest.mark.parametrize(
    "sent", [b"", b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\n{}", b"no\r\n"]
)
def test_a_connection_that_breaks_is_an_error(sent: bytes) -> None:
    def answer(connection: socket.socket, _: threading.Event) -> None:
        connection.sendall(sent)

    with (
        raw_server(answer) as address,
        OnlineStore(address, SECONDS) as store,
        pytest.raises(OnlineStoreError, match="could not be reached"),
    ):
        store.read(CARD)


def test_a_store_that_is_down_is_an_error() -> None:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
    with (
        OnlineStore(f"http://127.0.0.1:{port}", SECONDS) as store,
        pytest.raises(OnlineStoreError, match="could not be reached"),
    ):
        store.read(CARD)


@pytest.mark.parametrize("address", ["", "127.0.0.1:6566", f"http://user:{MARKER}@[", "ftp://x"])
def test_a_wrong_address_is_an_error_without_the_address(address: str) -> None:
    with OnlineStore(address, SECONDS) as store, pytest.raises(OnlineStoreError) as caught:
        store.read(CARD)
    assert MARKER not in shown(caught.value)


def test_a_proxy_of_the_machine_is_not_used(
    feast: FakeFeast, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    with OnlineStore(feast.address, SECONDS) as store:
        assert store.read(CARD).version == 0


def frame(*events: CardTransaction) -> pd.DataFrame:
    return pd.DataFrame(
        {
            TRANSACTION_ID: pd.Series([row.transaction_id for row in events], dtype="str"),
            TRANSACTION_TIME: pd.Series([row.time for row in events], dtype="datetime64[us]"),
            CARD_ID: pd.Series([row.card_id for row in events], dtype="int64"),
            AMOUNT: pd.Series([row.amount for row in events], dtype="float64"),
        }
    )


def random_events(rows: int = 600, cards: int = 7) -> list[CardTransaction]:
    """Steps of 12 hours give many ties, and the last cards have gaps over 30 days."""
    generator = np.random.default_rng(4)
    steps = np.sort(generator.integers(0, 400, rows))
    chosen = generator.choice(cards, rows, p=np.array([40, 30, 20, 7, 1, 1, 1]) / 100)
    return [
        event(f"t{number}", NOW + timedelta(hours=12 * int(step)), float(amount), int(card))
        for number, (step, card, amount) in enumerate(
            zip(steps, chosen, generator.lognormal(3, 1, rows), strict=True)
        )
    ]


def test_the_load_gives_the_same_as_one_by_one(store: OnlineStore) -> None:
    events = random_events()
    expected: dict[int, CardHistory] = {}
    for transaction in events:
        kept = expected.get(transaction.card_id, CardHistory(transaction.card_id))
        expected[transaction.card_id] = kept.add(transaction)
    assert load_histories(store, frame(*events), cards_per_call=3) == 7
    assert {card: store.read(card).history for card in expected} == expected
    assert sum(len(kept.transactions) for kept in expected.values()) < len(events)


def test_the_load_keeps_what_a_tied_transaction_needs(store: OnlineStore) -> None:
    old = [event("old", NOW - timedelta(days=90)), event("before", NOW - timedelta(days=60))]
    load_histories(store, frame(*old, event("b"), event("a")))
    kept = store.read(CARD).history.transactions
    assert [row.transaction_id for row in kept] == ["before", "b", "a"]


def test_the_load_calls_the_store_in_batches(store: OnlineStore, feast: FakeFeast) -> None:
    events = [event(str(card), card=card) for card in range(5)]
    load_histories(store, frame(*events), cards_per_call=2)
    sizes = [len((body.get("entities") or body.get("df"))["card_id"]) for _, body in feast.calls]
    assert sizes == [2, 2, 1, 2, 2, 2, 2, 1, 1]


def test_loading_again_changes_nothing(store: OnlineStore, feast: FakeFeast) -> None:
    events = random_events()
    assert load_histories(store, frame(*events)) == 7
    rows, writes = dict(feast.rows), feast.writes
    assert load_histories(store, frame(*events)) == 0
    assert (feast.rows, feast.writes) == (rows, writes)


def test_a_load_that_stopped_halfway_can_be_finished(store: OnlineStore) -> None:
    events = [event("a", card=1), event("b", card=2)]
    load_histories(store, frame(events[0]))
    assert load_histories(store, frame(*events)) == 1
    assert store.read(2).history == history(events[1])


def test_a_card_with_another_history_stops_the_load(store: OnlineStore, feast: FakeFeast) -> None:
    """It may have later transactions, so nothing at all is written."""
    later = history(event("a", card=2), event("later", NOW + timedelta(days=1), card=2))
    store.save(store.read(2), later)
    events = [event("b", card=1), event("a", card=2)]
    with pytest.raises(OnlineStoreError, match="1 cards"):
        load_histories(store, frame(*events), cards_per_call=1)
    assert feast.writes == 1
    assert store.read(2).history == later


def test_a_load_that_was_dropped_is_an_error(store: OnlineStore, feast: FakeFeast) -> None:
    other = encoded(["other", "2019-06-01T12:00:00", 1.0], card=2)
    feast.before_write = lambda: feast.write(2, other, FIRST)
    with pytest.raises(OnlineStoreError, match="not kept"):
        load_histories(store, frame(event("a", card=1), event("b", card=2)))


def changed(name: str, value: object) -> pd.DataFrame:
    columns: dict[str, Any] = {name: value}
    return frame(event("a"), event("b", card=6)).assign(**columns)


TIMES = pd.Series([NOW, NOW])
BAD_FRAMES: dict[str, tuple[pd.DataFrame, str]] = {
    "no rows": (frame(), "no transactions"),
    "no amount": (frame(event("a")).drop(columns=AMOUNT), "Missing column: amt"),
    "repeated column": (
        pd.concat([frame(event("a")), frame(event("a"))[[AMOUNT]]], axis="columns"),
        "repeated names",
    ),
    "repeated transaction": (changed(TRANSACTION_ID, "a"), "repeated values"),
    "wrong order": (
        frame(event("a", NOW + timedelta(seconds=1)), event("b", card=6)),
        "not in order",
    ),
    "missing id": (changed(TRANSACTION_ID, pd.Series(["a", None], dtype="str")), "id must be"),
    "empty id": (changed(TRANSACTION_ID, pd.Series(["a", ""], dtype="str")), "id must be"),
    "id as number": (changed(TRANSACTION_ID, [1, 2]), "type str"),
    "missing time": (
        changed(TRANSACTION_TIME, pd.Series([NOW, None], dtype="datetime64[us]")),
        "not in order",
    ),
    "nanoseconds": (changed(TRANSACTION_TIME, TIMES.astype("datetime64[ns]")), "type datetime"),
    "time zone": (changed(TRANSACTION_TIME, TIMES.dt.tz_localize("UTC")), "type datetime"),
    "card as float": (changed(CARD_ID, [1.0, 2.0]), "type int64"),
    "missing card": (changed(CARD_ID, pd.Series([1, None], dtype="Int64")), "type int64"),
    "missing amount": (changed(AMOUNT, [1.0, float("nan")]), "positive and finite"),
    "infinite amount": (changed(AMOUNT, [1.0, float("inf")]), "positive and finite"),
    "zero amount": (changed(AMOUNT, [1.0, 0.0]), "positive and finite"),
    # The rounded amounts would be stored as other values than the ones of the stream.
    "rounded amount": (changed(AMOUNT, np.array([4.97, 1.1], dtype="float32")), "type float64"),
    "whole amount": (changed(AMOUNT, [1, 2]), "type float64"),
}


@pytest.mark.parametrize(("transactions", "reason"), BAD_FRAMES.values(), ids=list(BAD_FRAMES))
def test_bad_transactions_are_not_loaded(
    store: OnlineStore, feast: FakeFeast, transactions: pd.DataFrame, reason: str
) -> None:
    with pytest.raises(ValueError, match=reason):
        load_histories(store, transactions)
    assert not feast.calls


@pytest.mark.parametrize("cards_per_call", [0, -1])
def test_a_batch_needs_a_card(store: OnlineStore, cards_per_call: int) -> None:
    with pytest.raises(ValueError, match="at least one card"):
        load_histories(store, frame(event("a")), cards_per_call)


FEAST = "http://127.0.0.1:6566"
EXACT = datetime(2019, 6, 1, 12, 30, 15, 123457)


@pytest.fixture
def real_store() -> Iterator[OnlineStore]:
    """The Feast of compose.yaml, for the tests marked `stack`."""
    with OnlineStore(FEAST, 15.0) as opened:
        yield opened


@pytest.fixture
def new_card() -> int:
    """Far above the cards of the dataset, which are below 1,000. Tests never delete anything."""
    return random.SystemRandom().randrange(10**12, 2**62)


@pytest.mark.stack
def test_feast_gives_an_empty_history_to_a_new_card(real_store: OnlineStore, new_card: int) -> None:
    assert real_store.read(new_card) == StoredHistory(CardHistory(new_card), version=0)


@pytest.mark.stack
def test_feast_keeps_tied_transactions_exactly(real_store: OnlineStore, new_card: int) -> None:
    saved = real_store.read(new_card)
    for name in ("a", "b"):
        saved = real_store.save(saved, saved.history.add(event(name, EXACT, 0.1 + 0.2, new_card)))
    found = real_store.read(new_card)
    assert found.version == 2
    assert found.history.transactions == (
        event("a", EXACT, 0.1 + 0.2, new_card),
        event("b", EXACT, 0.1 + 0.2, new_card),
    )


@pytest.mark.stack
def test_a_write_dropped_by_feast_is_an_error(real_store: OnlineStore, new_card: int) -> None:
    before = real_store.read(new_card)
    first = real_store.save(before, before.history.add(event("first", EXACT, 0.1 + 0.2, new_card)))
    with pytest.raises(OnlineStoreError, match="not kept"):
        real_store.save(before, before.history.add(event("late", EXACT, 0.1 + 0.2, new_card)))
    assert real_store.read(new_card) == first


@pytest.mark.stack
def test_a_value_in_feast_that_is_not_a_history_is_refused(
    real_store: OnlineStore, new_card: int
) -> None:
    rows = {
        "card_id": [new_card],
        "history": ["not a history"],
        "event_timestamp": ["1970-01-01T00:00:01Z"],
    }
    httpx.post(
        f"{FEAST}/write-to-online-store",
        json={"feature_view_name": "card_history", "df": rows},
        timeout=15.0,
    ).raise_for_status()
    with pytest.raises(OnlineStoreError, match="not a valid history"):
        real_store.read(new_card)


@pytest.mark.stack
def test_an_error_of_feast_is_an_error(real_store: OnlineStore) -> None:
    with pytest.raises(OnlineStoreError, match="status 500"):
        real_store.read(2**63)


@pytest.mark.stack
def test_feast_keeps_a_load_and_a_second_one_changes_nothing(
    real_store: OnlineStore, new_card: int
) -> None:
    # As many transactions as the busiest card has in 30 days, and two older ones.
    times = [NOW - timedelta(days=90), NOW - timedelta(days=80)]
    times += [NOW + timedelta(hours=hour) for hour in range(361)]
    rows = [
        event(f"{owner}-{number}", at, 0.1 * (number + 1), owner)
        for number, at in enumerate(times)
        for owner in (new_card, new_card + 1)
    ]
    transactions = frame(*rows)
    assert load_histories(real_store, transactions) == 2
    assert load_histories(real_store, transactions) == 0
    for owner in (new_card, new_card + 1):
        found = real_store.read(owner)
        assert found.version == 1
        assert found.history.transactions == tuple(row for row in rows if row.card_id == owner)[2:]
