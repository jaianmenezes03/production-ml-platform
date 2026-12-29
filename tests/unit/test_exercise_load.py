"""The client of the exercises, against a real server whose answers are chosen by the test."""

import json
import math
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

import exercise_load
from exercise import ExerciseError
from exercise_load import Load
from fraud_platform.registry.answers import ExpectedAnswer, ExpectedAnswers
from fraud_platform.registry.policy import Decision, DecisionPolicy

KEY = "key-of-the-exercise"
EXPECTED = ExpectedAnswers(
    "d" * 64,
    DecisionPolicy(review=0.3, decline=math.inf),
    (
        ExpectedAnswer({"card_id": 1}, 0.1, Decision.APPROVE),
        ExpectedAnswer({"card_id": 2}, 0.9, Decision.REVIEW),
    ),
)
# None ends the connection without an answer.
Answer = tuple[int, dict[str, Any]] | None


def right(card: int) -> Answer:
    return 200, {
        "score": 0.1 if card == 1 else 0.9,
        "decision": "approve" if card == 1 else "review",
        "thresholds": {"review": 0.3, "decline": None},
        "model": {"digest": "d" * 64},
    }


def other_thresholds(card: int) -> Answer:
    answer = right(card)
    assert answer is not None
    return 200, {**answer[1], "thresholds": {"review": 0.3, "decline": 1.0}}


def slow(card: int) -> Answer:
    time.sleep(0.5)
    return right(card)


class Pod:
    def __init__(self) -> None:
        self.answer: Callable[[int], Answer] = right
        self.connections: set[tuple[str, int]] = set()
        self.requests = 0
        pod = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self) -> None:
                assert self.headers["X-API-Key"] == KEY
                assert self.path == "/v1/predictions"
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                pod.connections.add(self.client_address)
                pod.requests += 1
                answer = pod.answer(body["card_id"])
                if answer is None:
                    self.close_connection = True
                    return
                content = json.dumps(answer[1]).encode()
                self.send_response(answer[0])
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def log_message(self, *_: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def pod(monkeypatch: pytest.MonkeyPatch) -> Iterator[Pod]:
    monkeypatch.setattr(exercise_load, "RIGHT_IN_A_ROW", 10)
    monkeypatch.setattr(exercise_load, "PAUSE", 0.01)
    one = Pod()
    thread = threading.Thread(target=one.server.serve_forever, args=(0.01,))
    thread.start()
    yield one
    one.server.shutdown()
    thread.join()
    one.server.server_close()


def test_right_answers_are_counted_and_have_no_failure(pod: Pod) -> None:
    with Load(pod.address, KEY, EXPECTED) as load:
        assert load.wait_for_right_answers(10) is None
    counts = load.counts()
    assert counts.pop("right") == pod.requests >= 10
    assert counts == {"per_second": 50, "wrong": {}, "errors": {}}
    assert len(pod.connections) == pod.requests


@pytest.mark.parametrize(
    ("answer", "kind", "label"),
    [
        (lambda _: (503, {"code": "store_unavailable"}), "errors", "store_unavailable"),
        (lambda _: None, "errors", "connection"),
        (other_thresholds, "wrong", "the thresholds are not the expected ones"),
        (slow, "errors", "timeout"),
    ],
)
def test_a_failure_is_seen_and_so_is_its_end(
    pod: Pod,
    monkeypatch: pytest.MonkeyPatch,
    answer: Callable[[int], Answer],
    kind: str,
    label: str,
) -> None:
    if label == "timeout":
        monkeypatch.setattr(exercise_load, "REQUEST_SECONDS", 0.2)
    with Load(pod.address, KEY, EXPECTED) as load:
        load.wait_for_right_answers(10)
        load.begin_count()
        start = time.monotonic()
        pod.answer = answer
        first = load.wait_for_failure(label, 10)
        # Another one, so that the first and the last are not the same.
        time.sleep(0.1)
        back = time.monotonic()
        pod.answer = right
        last = load.wait_for_right_answers(10)
        end = time.monotonic()
    assert last is not None
    # The clock of Windows moves in steps, so two close moments can be equal.
    assert start <= first.seconds < last.seconds <= end
    assert last.seconds > back - 0.1
    counts = load.counts()
    assert set(counts[kind]) == {label}
    assert counts[kind][label] >= 2
    assert counts["errors" if kind == "wrong" else "wrong"] == {}


def test_the_ones_before_the_count_begins_are_forgotten(pod: Pod) -> None:
    pod.answer = lambda _: None
    with Load(pod.address, KEY, EXPECTED) as load:
        load.wait_for_failure("connection", 10)
        pod.answer = right
        load.wait_for_right_answers(10)
        load.begin_count()
        assert load.wait_for_right_answers(10) is None
    assert load.counts()["errors"] == {}


def test_a_slow_answer_does_not_delay_the_next_requests(pod: Pod) -> None:
    pod.answer = slow
    with Load(pod.address, KEY, EXPECTED):
        time.sleep(0.45)
        # One after the other, there would be a single one.
        assert pod.requests >= 5


def test_waiting_has_a_limit_and_says_what_was_seen(pod: Pod) -> None:
    pod.answer = lambda _: (503, {"code": "service_full"})
    with Load(pod.address, KEY, EXPECTED) as load:
        load.wait_for_failure("service_full", 10)
        with pytest.raises(ExerciseError, match=r"No caller got 'connection'.*service_full"):
            load.wait_for_failure("connection", 0.05)
        with pytest.raises(ExerciseError, match=r"were not right.*service_full"):
            load.wait_for_right_answers(0.05)


def test_a_client_that_stopped_is_not_a_good_service(
    pod: Pod, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> None:
        raise ValueError("the client broke")

    monkeypatch.setattr(exercise_load, "difference", broken)
    with Load(pod.address, KEY, EXPECTED) as load:
        with pytest.raises(ExerciseError, match=r"The client stopped.*the client broke"):
            load.wait_for_right_answers(10)
        with pytest.raises(ExerciseError, match="The client stopped"):
            load.wait_for_failure("connection", 10)
