"""The HTTP side of the predictions, see ADR-014."""

import asyncio
import logging
import math
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fraud_platform.serving.access import ApiKeys, CallerLimit
from fraud_platform.serving.contract import (
    ErrorAnswer,
    ErrorCode,
    ModelAnswer,
    PredictionAnswer,
    PredictionRequest,
    ServiceError,
    answer_of,
    model_of,
    parse_request,
)
from fraud_platform.serving.scorer import Scorer
from fraud_platform.serving.settings import Settings

logger = logging.getLogger(__name__)

REQUEST_ID = "X-Request-ID"
KEY_HEADER = APIKeyHeader(name="X-API-Key", auto_error=False)
# The errors of any address, of the model and of a prediction.
COMMON = (ErrorCode.INTERNAL_ERROR,)
OF_MODEL = (*COMMON, ErrorCode.UNAUTHORIZED, ErrorCode.CALLER_LIMIT, ErrorCode.NOT_READY)
OF_PREDICTION = tuple(
    code for code in ErrorCode if code not in (ErrorCode.NOT_FOUND, ErrorCode.METHOD_NOT_ALLOWED)
)


def _documented(codes: tuple[ErrorCode, ...]) -> dict[int | str, dict[str, Any]]:
    answers: dict[int | str, dict[str, Any]] = {}
    for status in sorted({code.status for code in codes}):
        names = ", ".join(code.value for code in codes if code.status == status)
        answers[status] = {"model": ErrorAnswer, "description": f"Codes: {names}"}
    return answers


class RequestRecord:
    """Gives each request an id, logs it, and turns any failure into an error without details.

    The log has the address as the API declares it, because the real one is chosen by the caller.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        start = time.perf_counter()
        request_id = uuid.uuid4().hex
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        status = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                name = REQUEST_ID.lower().encode()
                message["headers"] = [*message["headers"], (name, request_id.encode())]
            await send(message)

        try:
            await self._app(scope, receive, send_with_id)
        except Exception:
            logger.exception("A request failed", extra={"fields": {"request_id": request_id}})
            if status is None:
                error = ServiceError(ErrorCode.INTERNAL_ERROR)
                state["code"] = error.code
                await _to_response(error, request_id)(scope, receive, send_with_id)
        finally:
            fields = {
                "request_id": request_id,
                "route": getattr(scope.get("route"), "path", None),
                "status": status,
                "code": state.get("code"),
                "caller": state.get("caller"),
                "milliseconds": round((time.perf_counter() - start) * 1000, 3),
            }
            logger.info("Request", extra={"fields": fields})


def _to_response(error: ServiceError, request_id: str) -> JSONResponse:
    headers = {} if error.retry_after is None else {"Retry-After": str(error.retry_after)}
    if error.code is ErrorCode.UNAUTHORIZED:
        headers["WWW-Authenticate"] = "ApiKey"
    return JSONResponse(
        error.answer(request_id).model_dump(mode="json"), error.code.status, headers
    )


async def _answer_service_error(request: Request, error: Exception) -> Response:
    if not isinstance(error, ServiceError):
        raise error
    request.state.code = error.code
    return _to_response(error, request.state.request_id)


async def _answer_http_error(request: Request, error: Exception) -> Response:
    """Only the framework raises these, for an address or a method that does not exist."""
    status = error.status_code if isinstance(error, HTTPException) else None
    known = {404: ErrorCode.NOT_FOUND, 405: ErrorCode.METHOD_NOT_ALLOWED}
    code = known.get(status or 500, ErrorCode.INTERNAL_ERROR)
    return await _answer_service_error(request, ServiceError(code))


async def _read_body(request: Request, limit: int, deadline: float) -> bytes:
    body = bytearray()
    try:
        async with asyncio.timeout_at(deadline):
            async for part in request.stream():
                body += part
                # The size that the caller declares can be missing or wrong.
                if len(body) > limit:
                    raise ServiceError(ErrorCode.REQUEST_TOO_LARGE)
    except (TimeoutError, ClientDisconnect):
        raise ServiceError(ErrorCode.REQUEST_INCOMPLETE) from None
    return bytes(body)


def _caller_check(settings: Settings) -> Callable[..., Awaitable[None]]:
    keys = ApiKeys({name: key.get_secret_value() for name, key in settings.keys.items()})
    limit = CallerLimit(settings.requests_per_second, settings.burst)

    async def check(request: Request, key: Annotated[str | None, Depends(KEY_HEADER)]) -> None:
        caller = None if key is None else keys.caller_of(key)
        if caller is None:
            raise ServiceError(ErrorCode.UNAUTHORIZED)
        request.state.caller = caller
        wait = limit.wait_of(caller, time.monotonic())
        if wait:
            raise ServiceError(ErrorCode.CALLER_LIMIT, retry_after=math.ceil(wait))

    return check


def create_app(settings: Settings, scorer: Scorer) -> FastAPI:
    # One for the whole app, so that a caller has the same limit at every address.
    caller_check = Depends(_caller_check(settings))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        scorer.start()
        yield
        await asyncio.to_thread(scorer.close)

    # The pages of documentation would load scripts from another site.
    app = FastAPI(
        title="Fraud scoring API",
        description="Scores one card transaction. The model was trained on simulated data.",
        version="1",
        lifespan=lifespan,
        openapi_url=None,
        redirect_slashes=False,
        exception_handlers={
            ServiceError: _answer_service_error,
            HTTPException: _answer_http_error,
        },
    )
    app.add_middleware(RequestRecord)

    @app.get("/healthz", responses=_documented(COMMON))
    async def healthz() -> dict[str, str]:
        """The process answers. It says nothing about the model."""
        return {"status": "alive"}

    @app.get("/readyz", responses=_documented((*COMMON, ErrorCode.NOT_READY)))
    async def readyz() -> dict[str, str]:
        """The model is loaded and warm, and no stop began. The store is not part of it."""
        if not scorer.is_ready:
            raise ServiceError(ErrorCode.NOT_READY)
        return {"status": "ready"}

    @app.get("/v1/model", dependencies=[caller_check], responses=_documented(OF_MODEL))
    async def model() -> ModelAnswer:
        """The model and the thresholds that this process loaded. It does not use the store."""
        return model_of(scorer.package)

    @app.post(
        "/v1/predictions",
        dependencies=[caller_check],
        responses=_documented(OF_PREDICTION),
        # The body is read by hand, to refuse the caller first and to limit its size and time.
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": PredictionRequest.model_json_schema()}},
            }
        },
    )
    async def predict(request: Request) -> PredictionAnswer:
        """Score one transaction with the history of its card, which does not change."""
        deadline = asyncio.get_running_loop().time() + settings.deadline_seconds
        # Before the body, because without a model there is nothing to do with it.
        package = scorer.package
        body = await _read_body(request, settings.max_body_bytes, deadline)
        outcome = await scorer.predict(parse_request(body), deadline)
        return answer_of(request.state.request_id, outcome.prediction, outcome.latest, package)

    return app
