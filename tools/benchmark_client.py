"""The callers of `benchmark_service`, in a container of their own beside the service."""

import argparse
import http.client
import itertools
import json
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

PATH = "/v1/predictions"
STATS = "/benchmark"
CONTROL_PORT = 9000
# The error of ADR-014, seen by a caller.
CALL_SECONDS = 0.5
# Host, port, key and the longest wait for an answer.
Address = tuple[str, int, str, float]
READY_SECONDS = 60.0
# All the callers together, before the clock starts.
WARM_UPS = 200
# Enough for every request of a fixed rate that waits for a slow one.
RATE_CALLERS = 16
PARITY_CALLERS = 4
clock = time.perf_counter


@dataclass
class Seen:
    """What one caller got. A failure is a code of the service, or how the connection ended."""

    seconds: list[float] = field(default_factory=list)
    failures: Counter[str] = field(default_factory=Counter)
    scores: list[tuple[int, float, str]] = field(default_factory=list)


class Caller:
    """One connection that stays open."""

    def __init__(self, host: str, port: int, key: str, seconds: float) -> None:
        self._connection = http.client.HTTPConnection(host, port, timeout=seconds)
        self._headers = {"X-API-Key": key, "Content-Type": "application/json"}

    def ask(self, body: bytes) -> tuple[int, dict[str, Any]]:
        try:
            self._connection.request("POST", PATH, body, self._headers)
            response = self._connection.getresponse()
            return response.status, json.loads(response.read())
        except BaseException:
            # The late answer of this request must never be taken for the next one.
            self._connection.close()
            raise

    def close(self) -> None:
        self._connection.close()


def call(host: str, port: int, method: str, path: str) -> tuple[int, bytes]:
    connection = http.client.HTTPConnection(host, port, timeout=READY_SECONDS)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def wait_until_ready(host: str, port: int) -> None:
    limit = time.monotonic() + READY_SECONDS
    while time.monotonic() < limit:
        try:
            if call(host, port, "GET", "/readyz")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(0.1)
    raise RuntimeError("The service did not get ready")


def callers(count: int, work: Callable[[int, Seen], None]) -> list[Seen]:
    """Each one in a thread. A problem that is not an answer of the service stops everything."""
    seen = [Seen() for _ in range(count)]
    problems: list[BaseException] = []

    def run(number: int) -> None:
        try:
            work(number, seen[number])
        except BaseException as error:
            problems.append(error)

    threads = [threading.Thread(target=run, args=(number,)) for number in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if problems:
        raise RuntimeError("A caller stopped") from problems[0]
    return seen


def ask_once(caller: Caller, place: int, request: dict[str, Any], start: float, seen: Seen) -> None:
    """`start` is when the request was due, so one that waited for another counts the wait."""
    try:
        status, answer = caller.ask(request["bytes"])
    except TimeoutError:
        seen.failures["timeout"] += 1
        return
    except (OSError, http.client.HTTPException):
        seen.failures["connection"] += 1
        return
    if status != 200:
        seen.failures[str(answer["code"])] += 1
        return
    seen.seconds.append(clock() - start)
    seen.scores.append((place, answer["score"], answer["decision"]))


def ask_all(
    address: Address,
    requests: list[dict[str, Any]],
    clients: int,
    order: Iterator[tuple[int, float | None]],
) -> list[Seen]:
    """`order` gives the place of each request and when it is due, or None for at once."""
    door = threading.Lock()

    def work(_: int, seen: Seen) -> None:
        caller = Caller(*address)
        try:
            while True:
                with door:
                    following = next(order, None)
                if following is None:
                    return
                place, due = following
                if due is not None:
                    time.sleep(max(0.0, due - clock()))
                ask_once(caller, place, requests[place], clock() if due is None else due, seen)
        finally:
            caller.close()

    return callers(clients, work)


def order_of(rows: int, case: dict[str, Any], seconds: float) -> Iterator[tuple[int, float | None]]:
    """A fixed number of clients that ask again at once, or a fixed rate that never waits."""
    start = clock()
    if case["rate"] is None:
        for number in itertools.count():
            if clock() - start >= seconds:
                return
            yield number % rows, None
    for number in range(round(case["rate"] * seconds)):
        yield number % rows, start + number / case["rate"]


def measure(
    address: Address,
    requests: list[dict[str, Any]],
    case: dict[str, Any],
    seconds: float,
) -> dict[str, Any]:
    host, port, *_ = address
    clients = case["clients"] or RATE_CALLERS
    warm = ask_all(address, requests, clients, ((n % len(requests), None) for n in range(WARM_UPS)))
    if not any(some.scores for some in warm):
        raise RuntimeError(f"Nothing was answered in the warm-up: {failures_of(warm)}")
    call(host, port, "POST", STATS)
    start = clock()
    seen = ask_all(address, requests, clients, order_of(len(requests), case, seconds))
    passed = clock() - start
    stats = json.loads(call(host, port, "GET", STATS)[1])
    require_expected(requests, seen)
    every = np.array([value for some in seen for value in some.seconds]) * 1000
    if not every.size:
        raise RuntimeError("Nothing was answered")
    p50, p95, p99 = np.percentile(every, [50, 95, 99])
    cpu = stats.pop("cpu_seconds")
    stats.pop("answered")
    return {
        **case,
        "predictions": every.size,
        "warm_up_failures": failures_of(warm),
        "failures": failures_of(seen),
        "seconds": passed,
        "per_second": every.size / passed,
        "p50_ms": float(p50),
        "p95_ms": float(p95),
        "p99_ms": float(p99),
        "longest_ms": float(every.max()),
        "mean_ms": float(every.mean()),
        "cpu_seconds_per_prediction": cpu / every.size,
        "cpus_used": cpu / passed,
        **stats,
    }


def failures_of(seen: list[Seen]) -> dict[str, int]:
    return dict(sum((some.failures for some in seen), Counter[str]()))


def differences(requests: list[dict[str, Any]], seen: list[Seen]) -> dict[str, Any]:
    scores = [score for some in seen for score in some.scores]
    wanted = [requests[place] for place, _, _ in scores]
    apart = [abs(found[1] - want["score"]) for found, want in zip(scores, wanted, strict=True)]
    return {
        "rows": len(scores),
        "different_decisions": sum(
            found[2] != want["decision"] for found, want in zip(scores, wanted, strict=True)
        ),
        "largest_difference": max(apart, default=0.0),
    }


def require_expected(requests: list[dict[str, Any]], seen: list[Seen]) -> None:
    """The parity already passed. This finds answers that got mixed under load."""
    found = differences(requests, seen)
    if found["different_decisions"] or not found["largest_difference"] <= 1e-6:
        raise RuntimeError(f"Wrong answers under load: {found}")


def parity(address: Address, requests: list[dict[str, Any]]) -> dict[str, Any]:
    """Each row once. Several callers, so that micro-batching really makes batches."""
    host, port, *_ = address
    call(host, port, "POST", STATS)
    order = ((place, None) for place in range(len(requests)))
    seen = ask_all(address, requests, PARITY_CALLERS, order)
    failures = [dict(some.failures) for some in seen if some.failures]
    if failures:
        raise RuntimeError(f"A row had no score: {failures}")
    stats = json.loads(call(host, port, "GET", STATS)[1])
    return {**differences(requests, seen), "rows_per_batch": stats["rows_per_batch"]}


def main(arguments: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", choices=["parity", "round"])
    parser.add_argument("requests", type=Path)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--key", required=True)
    parser.add_argument("--cases", type=json.loads, required=True, help="a JSON list")
    parser.add_argument("--seconds", type=float, default=10.0)
    parser.add_argument("--call-seconds", type=float, default=CALL_SECONDS)
    options = parser.parse_args(arguments)
    content = json.loads(options.requests.read_text(encoding="utf-8"))
    requests = [{**row, "bytes": json.dumps(row["body"]).encode()} for row in content["rows"]]
    address = options.host, options.port, options.key, options.call_seconds
    found = []
    for case in options.cases:
        call(options.host, CONTROL_PORT, "POST", f"/{case['version']}")
        wait_until_ready(options.host, options.port)
        if options.work == "parity":
            found.append({**case, **parity(address, requests)})
        else:
            timed = requests[: content["timed"]]
            found.append(measure(address, timed, case, options.seconds))
    call(options.host, CONTROL_PORT, "DELETE", "/")
    sys.stdout.write(json.dumps(found) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
