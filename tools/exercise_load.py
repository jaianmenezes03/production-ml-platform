"""The normal load of ADR-014 during an exercise, from a client that knows the right answers."""

import asyncio
import itertools
import threading
import time
from collections import Counter
from typing import Any

import httpx

from exercise import ExerciseError, Moment
from fraud_platform.registry.answers import ExpectedAnswer, ExpectedAnswers
from release_check import PATH, code_of, difference

# Predictions per second. Each one is sent when it is due, also if the ones before have no answer.
RATE = 50
# Of each prediction. Above the time limit of the service, so that its own error arrives.
REQUEST_SECONDS = 5.0
# With so many right answers one after the other, there is no incident. It takes 10 seconds or more.
RIGHT_IN_A_ROW = 500
PAUSE = 0.1


class Load:
    """Every prediction has its own connection, because Kubernetes chooses a pod for each one."""

    def __init__(self, address: str, key: str, expected: ExpectedAnswers) -> None:
        self._address = address
        self._key = key
        self._expected = expected
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._problem: BaseException | None = None
        self._in_a_row = 0
        self.begin_count()

    def begin_count(self) -> None:
        with self._lock:
            self._right = 0
            self._wrong: Counter[str] = Counter()
            self._errors: Counter[str] = Counter()
            self._first: dict[str, Moment] = {}
            self._last_failure: Moment | None = None

    def __enter__(self) -> "Load":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()

    def counts(self) -> dict[str, Any]:
        """A wrong answer looks good to the caller. An error does not."""
        with self._lock:
            return {
                "per_second": RATE,
                "right": self._right,
                "wrong": dict(self._wrong),
                "errors": dict(self._errors),
            }

    def wait_for_failure(self, symptom: str, seconds: float) -> Moment:
        """Gives back when a caller saw the symptom for the first time."""
        limit = time.monotonic() + seconds
        while True:
            self._require_running()
            with self._lock:
                if symptom in self._first:
                    return self._first[symptom]
            if time.monotonic() > limit:
                raise ExerciseError(
                    f"No caller got '{symptom}' in {seconds:g} seconds: {self.counts()}"
                )
            time.sleep(PAUSE)

    def wait_for_right_answers(self, seconds: float) -> Moment | None:
        """Gives back when the last failure was seen, if there was one."""
        limit = time.monotonic() + seconds
        while True:
            self._require_running()
            with self._lock:
                if self._in_a_row >= RIGHT_IN_A_ROW:
                    return self._last_failure
            if time.monotonic() > limit:
                raise ExerciseError(
                    f"The answers were not right in {seconds:g} seconds: {self.counts()}"
                )
            time.sleep(PAUSE)

    def _require_running(self) -> None:
        # Without this, a client that stopped would look like a service without failures.
        if not self._thread.is_alive():
            raise ExerciseError(f"The client stopped: {self._problem!r}")

    def _run(self) -> None:
        try:
            asyncio.run(self._send())
        except BaseException as error:
            self._problem = error

    async def _send(self) -> None:
        async with (
            httpx.AsyncClient(
                headers={"X-API-Key": self._key},
                limits=httpx.Limits(max_connections=None, max_keepalive_connections=0),
                timeout=REQUEST_SECONDS,
                trust_env=False,
            ) as client,
            asyncio.TaskGroup() as group,
        ):
            start = time.monotonic()
            for number, answer in enumerate(itertools.cycle(self._expected.answers)):
                await asyncio.sleep(max(0.0, start + number / RATE - time.monotonic()))
                if self._stop.is_set():
                    return
                group.create_task(self._ask(client, answer))

    async def _ask(self, client: httpx.AsyncClient, answer: ExpectedAnswer) -> None:
        try:
            async with asyncio.timeout(REQUEST_SECONDS):
                response = await client.post(self._address + PATH, json=answer.request)
        except (TimeoutError, httpx.TimeoutException):
            self._add(self._errors, "timeout")
        except httpx.TransportError:
            self._add(self._errors, "connection")
        else:
            if response.status_code != 200:
                self._add(self._errors, code_of(response))
            elif problem := difference(self._expected, answer, response):
                self._add(self._wrong, problem)
            else:
                self._add_right()

    def _add_right(self) -> None:
        with self._lock:
            self._right += 1
            self._in_a_row += 1

    def _add(self, failures: Counter[str], label: str) -> None:
        moment = Moment.now()
        with self._lock:
            failures[label] += 1
            self._first.setdefault(label, moment)
            self._last_failure = moment
            self._in_a_row = 0
