"""The service inside its image, with another way to run the trees and the time of each part.

Only for `benchmark_service`. Nothing of the service changes, its classes are replaced here.
"""

import argparse
import functools
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack
from contextvars import ContextVar
from typing import Any
from unittest.mock import patch

import numpy as np
import pandas as pd
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from benchmark_worker import peak_memory_mb
from fraud_platform.features.history import CardHistory
from fraud_platform.features.online_store import OnlineStore, StoredHistory
from fraud_platform.registry.package import ModelPackage
from fraud_platform.serving import __main__ as command
from fraud_platform.serving import api
from fraud_platform.serving import scorer as scoring
from fraud_platform.serving.contract import parse_request
from fraud_platform.serving.prediction import NativeXGBoost, Predictor, ScoringRequest
from fraud_platform.serving.settings import Settings
from onnx_trees import OnnxTrees

# Of the benchmark, beside the addresses of the service.
STATS = "/benchmark"
# In the order in which they happen.
PARTS = (
    *("access", "body", "validation", "waiting", "store", "features", "score", "decision"),
    *("return", "answer", "log"),
)
# The limit of Phase 3 for a read of the store.
SLOW_READ_SECONDS = 0.05
clock = time.perf_counter


class BatchedXGBoost(NativeXGBoost):
    """Micro-batching. Scores that wait for each other go to the trees together.

    Without a pause, a batch is what arrived while the one before it ran.
    """

    def __init__(self, package: ModelPackage, pause: float = 0.0) -> None:
        super().__init__(package)
        self._pause = pause
        self._door, self._turn = threading.Lock(), threading.Lock()
        self._waiting: list[_Asked] = []
        self.rows = self.batches = 0

    def uncalibrated(self, row: np.ndarray) -> np.ndarray:
        asked = _Asked(row)
        with self._door:
            self._waiting.append(asked)
        if self._pause:
            time.sleep(self._pause)
        with self._turn:
            if asked.found is None:
                self._run()
        if asked.found is None:
            raise RuntimeError("The batch of this score failed")
        return asked.found

    def _run(self) -> None:
        with self._door:
            batch, self._waiting = self._waiting, []
        found = super().uncalibrated(np.vstack([asked.row for asked in batch]))
        for place, asked in enumerate(batch):
            asked.found = found[place : place + 1]
        self.rows += len(batch)
        self.batches += 1


class _Asked:
    def __init__(self, row: np.ndarray) -> None:
        self.row = row
        self.found: np.ndarray | None = None


VERSIONS: dict[str, Callable[[ModelPackage], NativeXGBoost]] = {
    "xgboost": NativeXGBoost,
    "onnx": OnnxTrees,
    "batch": BatchedXGBoost,
    "batch-2ms": lambda package: BatchedXGBoost(package, 0.002),
}


class Trace:
    """The time of each part of one request, and separately of all of it."""

    def __init__(self) -> None:
        self.start = self.last = clock()
        self.parts: dict[str, float] = {}
        self.total = 0.0

    def add(self, part: str, start: float) -> None:
        self.last = clock()
        self.parts[part] = self.last - start


class Recorder:
    """Keeps the traces of the predictions that were answered, and the work since the last reset."""

    def __init__(self) -> None:
        self._traces: list[Trace] = []
        self._cpu = 0.0
        self.trees: NativeXGBoost | None = None
        self._batches = (0, 0)

    def keep(self, trace: Trace) -> None:
        if set(trace.parts) == set(PARTS):
            self._traces.append(trace)

    def reset(self) -> None:
        self._traces = []
        self._batches = self._counts()
        self._cpu = time.process_time()

    def stats(self) -> dict[str, Any]:
        cpu = time.process_time() - self._cpu
        traces = self._traces
        rows, batches = (a - b for a, b in zip(self._counts(), self._batches, strict=True))
        return {
            "answered": len(traces),
            "cpu_seconds": cpu,
            "peak_memory_mb": peak_memory_mb(),
            "service_mean_ms": _mean_ms([trace.total for trace in traces]),
            "parts_ms": {part: _mean_ms([trace.parts[part] for trace in traces]) for part in PARTS},
            "slow_reads": sum(trace.parts["store"] > SLOW_READ_SECONDS for trace in traces),
            "rows_per_batch": rows / batches if batches else None,
        }

    def _counts(self) -> tuple[int, int]:
        trees = self.trees
        return (trees.rows, trees.batches) if isinstance(trees, BatchedXGBoost) else (0, 0)


def _mean_ms(seconds: list[float]) -> float:
    return sum(seconds) / len(seconds) * 1000 if seconds else 0.0


# Of the request in the event loop, and of the prediction in its thread.
CURRENT: ContextVar[Trace | None] = ContextVar("trace", default=None)


class _OfThread(threading.local):
    # None in the warm-up, which is not a request.
    trace: Trace | None = None


OF_THREAD = _OfThread()


class TracedScorer(scoring.Scorer):
    def __init__(self, settings: Settings, on_failure: Callable[[], None]) -> None:
        super().__init__(settings, on_failure)
        # By the identity of the request, which lives until its answer.
        self._traces: dict[int, tuple[Trace, float]] = {}

    async def predict(self, request: ScoringRequest, deadline: float) -> scoring.Outcome:
        trace = CURRENT.get()
        if trace is None:
            raise RuntimeError("A prediction without a request")
        self._traces[id(request)] = trace, clock()
        try:
            outcome = await super().predict(request, deadline)
        finally:
            self._traces.pop(id(request), None)
        trace.add("return", trace.last)
        return outcome

    def _predict(self, model: scoring._Model, request: ScoringRequest) -> scoring.Outcome:
        found = self._traces.get(id(request))
        if found is None:
            return super()._predict(model, request)
        trace, asked = found
        trace.add("waiting", asked)
        OF_THREAD.trace = trace
        try:
            outcome = super()._predict(model, request)
            trace.add("decision", trace.last)
            return outcome
        finally:
            OF_THREAD.trace = None


class TracedPredictor(Predictor):
    def __init__(self, package: ModelPackage, trees: NativeXGBoost) -> None:
        super().__init__(package)
        self._native = trees

    def features(self, request: ScoringRequest, history: CardHistory) -> pd.DataFrame:
        return timed("features", super().features, request, history)

    def score(self, features: pd.DataFrame) -> float:
        return timed("score", super().score, features)


def timed[**P, T](part: str, function: Callable[P, T], *arguments: P.args, **named: P.kwargs) -> T:
    start = clock()
    found = function(*arguments, **named)
    trace = OF_THREAD.trace
    if trace is not None:
        trace.add(part, start)
    return found


class TracedApp:
    """Around the whole service, so its total does not come from the sum of the parts."""

    def __init__(self, app: ASGIApp, recorder: Recorder) -> None:
        self._app = app
        self._recorder = recorder

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == STATS:
            if scope["method"] == "POST":
                self._recorder.reset()
            await JSONResponse(self._recorder.stats())(scope, receive, send)
            return
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        trace = Trace()
        CURRENT.set(trace)

        async def send_timed(message: Message) -> None:
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                trace.add("answer", trace.last)

        await self._app(scope, receive, send_timed)
        trace.add("log", trace.last)
        trace.total = clock() - trace.start
        self._recorder.keep(trace)


def replaced(version: str) -> AbstractContextManager[object]:
    """While it is open, a new server of the service is the one of the benchmark."""
    recorder = Recorder()
    read_body, read = api._read_body, OnlineStore.read

    def make_app(settings: Settings, scorer: scoring.Scorer) -> ASGIApp:
        return TracedApp(api.create_app(settings, scorer), recorder)

    def make_predictor(package: ModelPackage) -> Predictor:
        recorder.trees = VERSIONS[version](package)
        return TracedPredictor(package, recorder.trees)

    async def traced_body(request: Request, limit: int, deadline: float) -> bytes:
        trace = CURRENT.get()
        if trace is None:
            raise RuntimeError("A body without a request")
        trace.add("access", trace.start)
        body = await read_body(request, limit, deadline)
        trace.add("body", trace.last)
        return body

    def traced_parse(body: bytes) -> ScoringRequest:
        trace = CURRENT.get()
        if trace is None:
            raise RuntimeError("A body without a request")
        start = clock()
        request = parse_request(body)
        trace.add("validation", start)
        return request

    @functools.wraps(read)
    def traced_read(store: OnlineStore, card_id: int) -> StoredHistory:
        return timed("store", read, store, card_id)

    stack = ExitStack()
    for owner, name, new in (
        (command, "create_app", make_app),
        (command, "Scorer", TracedScorer),
        (scoring, "Predictor", make_predictor),
        (api, "_read_body", traced_body),
        (api, "parse_request", traced_parse),
        (OnlineStore, "read", traced_read),
    ):
        stack.enter_context(patch.object(owner, name, new))
    return stack


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=VERSIONS)
    with replaced(parser.parse_args().version):
        command.main()


if __name__ == "__main__":
    main()
