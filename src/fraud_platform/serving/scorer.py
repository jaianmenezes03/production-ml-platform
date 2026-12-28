"""Loads the model, warms it up and makes the predictions, each one in a thread with its own
connection to the store."""

import asyncio
import gc
import logging
import math
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from queue import SimpleQueue

import pandas as pd

from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.online_store import OnlineStore, OnlineStoreError
from fraud_platform.features.schema import (
    AMOUNT,
    CARD_ID,
    CATEGORY,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
    TRANSACTION_ID,
    TRANSACTION_TIME,
)
from fraud_platform.registry.package import ModelPackage, PackageError, read_package
from fraud_platform.registry.reference import reference_transactions
from fraud_platform.serving.contract import ErrorCode, ServiceError
from fraud_platform.serving.prediction import Prediction, Predictor, ScoringRequest
from fraud_platform.serving.settings import Settings

logger = logging.getLogger(__name__)

# Of each thread, because the first scores are the slowest.
WARM_UPS = 20
WARM_UP_SECONDS = 60.0
# The parity of ADR-014.
SCORE_TOLERANCE = 1e-6


class WarmUpError(RuntimeError):
    """The model does not give the score that it gave when it was packed."""


@dataclass(frozen=True)
class Outcome:
    """`latest` is the time of the latest transaction in the history, or None for a new card."""

    prediction: Prediction
    latest: datetime | None


@dataclass(frozen=True)
class _Model:
    package: ModelPackage
    predictor: Predictor


class Scorer:
    """`on_failure` is called from another thread when the model cannot be used."""

    def __init__(self, settings: Settings, on_failure: Callable[[], None]) -> None:
        self._settings = settings
        self._on_failure = on_failure
        self._model: _Model | None = None
        self._stopping = False
        self._threads = ThreadPoolExecutor(settings.connections, thread_name_prefix="prediction")
        self._slots = threading.BoundedSemaphore(settings.connections + settings.waiting)
        self._stores: SimpleQueue[OnlineStore] = SimpleQueue()
        self._loading = threading.Thread(target=self._load, name="loading")

    def start(self) -> None:
        """Returns at once, so that the service can already say that it is alive."""
        for _ in range(self._settings.connections):
            self._stores.put(OnlineStore(self._settings.store, self._settings.store_seconds))
        self._loading.start()

    def begin_stop(self) -> None:
        """Only turns `is_ready` off. Requests that still arrive are answered."""
        self._stopping = True

    def close(self) -> None:
        """Waits for the predictions that were accepted."""
        self._loading.join()
        self._threads.shutdown()
        while not self._stores.empty():
            self._stores.get().close()

    @property
    def is_ready(self) -> bool:
        return self._model is not None and not self._stopping

    @property
    def package(self) -> ModelPackage:
        return self._require_model().package

    async def predict(self, request: ScoringRequest, deadline: float) -> Outcome:
        """The deadline is a time of the event loop."""
        model = self._require_model()
        # Kept until the thread really ends, also when nobody waits for the answer any more.
        if not self._slots.acquire(blocking=False):
            raise ServiceError(ErrorCode.SERVICE_FULL)
        future = self._threads.submit(self._predict, model, request)
        future.add_done_callback(lambda _: self._slots.release())
        try:
            async with asyncio.timeout_at(deadline):
                return await asyncio.wrap_future(future)
        except TimeoutError:
            # Only one that never started can still be cancelled.
            never_started = future.cancel()
            raise ServiceError(
                ErrorCode.CONNECTIONS_BUSY if never_started else ErrorCode.PREDICTION_LATE
            ) from None

    def _require_model(self) -> _Model:
        if self._model is None:
            raise ServiceError(ErrorCode.NOT_READY)
        return self._model

    def _predict(self, model: _Model, request: ScoringRequest) -> Outcome:
        # There is one for each thread, so this never waits.
        store = self._stores.get()
        try:
            history = store.read(request.transaction.card_id).history
        except OnlineStoreError as error:
            # Its text never has values, and says if the store was late, down or wrong.
            logger.warning("%s", error)
            raise ServiceError(ErrorCode.STORE_UNAVAILABLE) from None
        finally:
            self._stores.put(store)
        try:
            features = model.predictor.features(request, history)
        except ValueError:
            raise ServiceError(ErrorCode.HISTORY_CONFLICT) from None
        score = model.predictor.score(features)
        latest = history.transactions[-1].time if history.transactions else None
        return Outcome(Prediction(score, model.package.policy.decide(score)), latest)

    def _load(self) -> None:
        try:
            start = time.perf_counter()
            package = read_package(self._settings.package, self._settings.digest)
            model = _Model(package, Predictor(package))
            loaded = time.perf_counter()
            self._warm_up(model)
            # A full collection stops everything for over 100 ms, mostly to look at the model and
            # the libraries, which never go away.
            gc.collect()
            gc.freeze()
            warm = time.perf_counter()
        except (PackageError, WarmUpError) as error:
            logger.error("The model cannot be used: %s", error)
            self._on_failure()
        except Exception:
            logger.exception("The model could not be loaded")
            self._on_failure()
        else:
            logger.info(
                "The model is ready",
                extra={
                    "fields": {
                        "model_version": package.origin.model_version,
                        "digest": package.origin.digest,
                        "load_seconds": round(loaded - start, 3),
                        "warm_up_seconds": round(warm - loaded, 3),
                    }
                },
            )
            self._model = model

    def _warm_up(self, model: _Model) -> None:
        together = threading.Barrier(self._settings.connections)
        request, history = _last_with_history(reference_transactions())

        def run() -> None:
            # Without it one thread could do the work of the others, which would stay cold.
            together.wait(WARM_UP_SECONDS)
            for _ in range(WARM_UPS):
                _require_expected(model, model.predictor.predict(request, history))

        for future in [self._threads.submit(run) for _ in range(self._settings.connections)]:
            future.result(WARM_UP_SECONDS)


def _require_expected(model: _Model, prediction: Prediction) -> None:
    expected = model.package.reference_score
    # Written so that NaN is refused.
    if not math.isclose(prediction.score, expected, rel_tol=0, abs_tol=SCORE_TOLERANCE):
        raise WarmUpError("The score of the reference transaction is not the expected one")
    if prediction.decision != model.package.policy.decide(expected):
        raise WarmUpError("The decision of the reference transaction is not the expected one")


def _last_with_history(transactions: pd.DataFrame) -> tuple[ScoringRequest, CardHistory]:
    rows = transactions.to_dict("records")
    known = [
        CardTransaction(
            row[TRANSACTION_ID], row[CARD_ID], row[TRANSACTION_TIME].to_pydatetime(), row[AMOUNT]
        )
        for row in rows
    ]
    last = rows[-1]
    request = ScoringRequest(
        transaction=known[-1],
        category=last[CATEGORY],
        latitude=last[LATITUDE],
        longitude=last[LONGITUDE],
        merchant_latitude=last[MERCHANT_LATITUDE],
        merchant_longitude=last[MERCHANT_LONGITUDE],
    )
    return request, CardHistory(known[-1].card_id, tuple(known[:-1]))
