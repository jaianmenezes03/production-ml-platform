"""Real requests against the running service, with the api and the scorer in front of a small
server that answers as Feast does."""

import json
import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from small_package import POLICY, write_small_package
from test_contract import GOOD
from test_online_store import FIRST, FakeFeast

from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.registry.package import read_package
from fraud_platform.registry.policy import DecisionPolicy
from fraud_platform.serving import scorer as scoring
from fraud_platform.serving.__main__ import JsonLines, Server
from fraud_platform.serving.contract import ErrorAnswer, parse_request
from fraud_platform.serving.prediction import Predictor, ScoringRequest
from fraud_platform.serving.settings import read_settings

pytestmark = pytest.mark.slow

KEY, OTHER_KEY = "k" * 32, "o" * 32
KNOWN = 77
LATEST = "2020-06-30T08:00:00"
PATH = "/v1/predictions"


@pytest.fixture(scope="module")
def package(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str]:
    folder = tmp_path_factory.mktemp("package") / "small"
    return folder, write_small_package(folder)


@pytest.fixture
def feast() -> Iterator[FakeFeast]:
    with FakeFeast() as server:
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        text = f'{{"card_id":{KNOWN},"transactions":[["before","{LATEST}",20.5]]}}'
        server.write(KNOWN, text, FIRST)
        yield server
        server.shutdown()


def environment(package: tuple[Path, str], store: str, **changes: object) -> dict[str, str]:
    # The limits of time are far above what a busy machine needs, except where a test changes them.
    values = {
        "package": package[0],
        "digest": package[1],
        "keys": json.dumps({"console": KEY, "other": OTHER_KEY}),
        "store": store,
        "port": 0,
        "connections": 2,
        "store_seconds": 10,
        "deadline_seconds": 20,
        "drain_seconds": 0,
        **changes,
    }
    return {f"FRAUD_API_{name.upper()}": str(value) for name, value in values.items()}


def wait_for(condition: Callable[[], object], seconds: float = 30) -> None:
    limit = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < limit, "it took too long"
        time.sleep(0.005)


@contextmanager
def running(settings: dict[str, str], ready: bool = True) -> Iterator[httpx.Client]:
    """The server of the command, in a thread of this process."""
    server = Server(read_settings(settings))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        wait_for(lambda: server.started)
        port = server.servers[0].sockets[0].getsockname()[1]
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            headers={"X-API-Key": KEY},
            timeout=30,
            trust_env=False,
        ) as client:
            if ready:
                wait_for(lambda: client.get("/readyz").is_success)
            yield client
    finally:
        server.should_exit = True
        thread.join(30)
    assert not thread.is_alive()


def assert_error(response: httpx.Response, status: int, code: str) -> ErrorAnswer:
    assert (response.status_code, response.json()["code"]) == (status, code)
    # Every error has exactly this format, and the id that is in the header.
    answer = ErrorAnswer.model_validate(response.json())
    assert set(response.json()) == {"code", "message", "request_id", "fields"}
    assert answer.request_id == response.headers["X-Request-ID"]
    assert "SECRET" not in response.text
    return answer


@pytest.fixture
def client(package: tuple[Path, str], feast: FakeFeast) -> Iterator[httpx.Client]:
    with running(environment(package, feast.address)) as client:
        yield client


@pytest.mark.parametrize("card", [KNOWN, 5])
def test_prediction_uses_the_history_of_the_card(
    client: httpx.Client, package: tuple[Path, str], card: int
) -> None:
    body = {**GOOD, "card_id": card}
    before = CardTransaction("before", KNOWN, datetime.fromisoformat(LATEST), 20.5)
    history = CardHistory(card, (before,) if card == KNOWN else ())
    expected = Predictor(read_package(*package)).predict(
        parse_request(json.dumps(body).encode()), history
    )
    response = client.post(PATH, json=body)
    assert response.status_code == 200
    assert response.json() == {
        "request_id": response.headers["X-Request-ID"],
        "score": expected.score,
        "decision": expected.decision.value,
        "thresholds": {"review": POLICY.review, "decline": POLICY.decline},
        "model": {"name": "fraud-model", "version": 7, "digest": package[1]},
        "card_known": card == KNOWN,
        "latest_known_transaction": LATEST if card == KNOWN else None,
    }


def test_bad_requests_get_their_own_error(client: httpx.Client, feast: FakeFeast) -> None:
    for key in (None, "", "SECRET", KEY + "x"):
        headers = {} if key is None else {"X-API-Key": key}
        address = client.base_url.join(PATH)
        response = httpx.post(address, content=b"SECRET", headers=headers)
        assert_error(response, 401, "unauthorized")
    assert_error(client.get("/SECRET"), 404, "not_found")
    assert_error(client.get("/docs"), 404, "not_found")
    assert_error(client.post(f"{PATH}/"), 404, "not_found")
    assert_error(client.get(PATH, params={"SECRET": "SECRET"}), 405, "method_not_allowed")
    invalid = assert_error(
        client.post(PATH, json={**GOOD, "category": "SECRET", "SECRET": 1}), 422, "invalid_request"
    )
    assert [problem.field for problem in invalid.fields] == ["category", None]
    assert not feast.calls


def test_size_of_the_body_is_limited(package: tuple[Path, str], feast: FakeFeast) -> None:
    body = json.dumps(GOOD).encode()
    with running(environment(package, feast.address, max_body_bytes=len(body))) as client:
        assert client.post(PATH, content=body).status_code == 200
        assert_error(client.post(PATH, content=body + b" "), 413, "request_too_large")
        # Without a declared size.
        parts = (b"SECRET" * 100 for _ in range(1000))
        assert_error(client.post(PATH, content=parts), 413, "request_too_large")


def test_body_that_never_ends_is_an_error(package: tuple[Path, str], feast: FakeFeast) -> None:
    settings = environment(package, feast.address, deadline_seconds=0.5, store_seconds=0.4)
    with (
        running(settings) as client,
        socket.create_connection(("127.0.0.1", client.base_url.port or 0)) as raw,
    ):
        raw.settimeout(20)
        raw.sendall(
            f"POST {PATH} HTTP/1.1\r\nHost: x\r\nX-API-Key: {KEY}\r\n"
            "Content-Length: 100\r\n\r\nSECRET".encode()
        )
        answer = raw.recv(65536).decode()
    assert answer.startswith("HTTP/1.1 408 ")
    assert "SECRET" not in answer


@pytest.mark.parametrize(
    "changes", [{"time": "2020-06-30T07:59:59"}, {"transaction_id": "before", "time": LATEST}]
)
def test_conflict_with_the_history_is_an_error(
    client: httpx.Client, changes: dict[str, Any]
) -> None:
    body = {**GOOD, "card_id": KNOWN, **changes}
    assert_error(client.post(PATH, json=body), 409, "history_conflict")


def test_the_model_is_the_one_that_was_loaded(
    client: httpx.Client, package: tuple[Path, str], feast: FakeFeast
) -> None:
    feast.shutdown()
    feast.server_close()
    response = client.get("/v1/model")
    assert response.status_code == 200
    assert response.json() == {
        "model": {"name": "fraud-model", "version": 7, "digest": package[1]},
        "thresholds": {"review": POLICY.review, "decline": POLICY.decline},
    }
    assert_error(client.get("/v1/model", headers={"X-API-Key": "x" * 32}), 401, "unauthorized")


def test_limit_is_of_each_caller(package: tuple[Path, str], feast: FakeFeast) -> None:
    settings = environment(package, feast.address, requests_per_second=0.01, burst=2)
    with running(settings) as client:
        assert [client.post(PATH, json=GOOD).status_code for _ in range(2)] == [200, 200]
        refused = client.post(PATH, json=GOOD)
        assert_error(refused, 429, "caller_limit")
        assert_error(client.get("/v1/model"), 429, "caller_limit")
        assert 90 < int(refused.headers["Retry-After"]) <= 100
        other = client.post(PATH, json=GOOD, headers={"X-API-Key": OTHER_KEY})
        assert other.status_code == 200
        # A wrong key does not use the limit of anyone, and the addresses of health have none.
        assert client.get("/readyz").is_success


def test_store_that_is_down_late_or_wrong_is_an_error(
    package: tuple[Path, str], feast: FakeFeast
) -> None:
    with running(environment(package, feast.address, store_seconds=0.5)) as client:
        feast.status = 500
        assert_error(client.post(PATH, json=GOOD), 503, "store_unavailable")
        feast.status = 200
        feast.edit = lambda _: {"SECRET": 1}
        assert_error(client.post(PATH, json=GOOD), 503, "store_unavailable")
        released = threading.Event()
        feast.edit = lambda _: released.wait(20)
        assert_error(client.post(PATH, json=GOOD), 503, "store_unavailable")
        released.set()
        feast.edit = lambda body: body
        assert client.post(PATH, json=GOOD).status_code == 200
    with running(environment(package, "http://127.0.0.1:9")) as client:
        assert_error(client.post(PATH, json=GOOD), 503, "store_unavailable")
        # Or every pod would leave at once, and the caller would lose the clear error.
        assert client.get("/readyz").is_success


def test_full_service_refuses_at_once_and_recovers(
    package: tuple[Path, str], feast: FakeFeast
) -> None:
    released = threading.Event()

    def hold(body: dict[str, Any]) -> object:
        released.wait(20)
        return body

    feast.edit = hold
    # Without a place to wait, the service is full as soon as the store has the first request.
    settings = environment(package, feast.address, connections=1, waiting=0)
    with running(settings) as client, ThreadPoolExecutor(1) as caller:
        accepted = caller.submit(client.post, PATH, json=GOOD)
        wait_for(lambda: feast.calls)
        assert_error(client.post(PATH, json=GOOD), 503, "service_full")
        released.set()
        assert accepted.result().status_code == 200
        assert client.post(PATH, json=GOOD).status_code == 200


def test_deadline_says_if_the_prediction_ever_started(
    package: tuple[Path, str], feast: FakeFeast
) -> None:
    """One connection and a store that never answers. The first request ends with the limit of the
    store, the second starts late and the third never starts."""
    feast.edit = lambda _: threading.Event().wait(30)
    settings = environment(
        package, feast.address, connections=1, waiting=2, store_seconds=1.8, deadline_seconds=3
    )
    with running(settings) as client, ThreadPoolExecutor(3) as callers:
        start = time.monotonic()
        answers = [callers.submit(client.post, PATH, json=GOOD) for _ in range(3)]
        codes = sorted(answer.result().json()["code"] for answer in answers)
        assert codes == ["connections_busy", "prediction_late", "store_unavailable"]
        assert time.monotonic() - start < 10


def test_failure_of_the_service_has_no_details(
    client: httpx.Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(*_: object) -> float:
        raise KeyError("SECRET")

    monkeypatch.setattr(Predictor, "score", fail)
    with caplog.at_level(logging.INFO, "fraud_platform"):
        answer = assert_error(client.post(PATH, json=GOOD), 500, "internal_error")
        wait_for(lambda: caplog.records[-1].getMessage() == "Request")
    lines = [JsonLines().format(record) for record in caplog.records]
    assert "SECRET" not in "".join(lines)
    failure, request = (json.loads(line) for line in lines[-2:])
    assert failure["exception"] == "KeyError"
    assert "test_api.py" in failure["where"][-1]
    assert failure["request_id"] == request["request_id"] == answer.request_id
    assert (request["status"], request["code"]) == (500, "internal_error")


def test_not_ready_until_the_warm_up_ends(
    package: tuple[Path, str], feast: FakeFeast, monkeypatch: pytest.MonkeyPatch
) -> None:
    warm = threading.Event()
    predict = Predictor.predict
    calls = []

    def slow(self: Predictor, request: ScoringRequest, history: CardHistory) -> object:
        calls.append(threading.get_ident())
        assert warm.wait(20)
        return predict(self, request, history)

    monkeypatch.setattr(Predictor, "predict", slow)
    with running(environment(package, feast.address), ready=False) as client:
        wait_for(lambda: len(calls) == 2)
        assert client.get("/healthz").json() == {"status": "alive"}
        assert_error(client.get("/readyz"), 503, "not_ready")
        assert_error(client.post(PATH, json=GOOD), 503, "not_ready")
        assert_error(client.get("/v1/model"), 503, "not_ready")
        warm.set()
        wait_for(lambda: client.get("/readyz").is_success)
        assert client.get("/readyz").json() == {"status": "ready"}
    # Every thread did its own part.
    assert [calls.count(thread) for thread in set(calls)] == [scoring.WARM_UPS] * 2


# Statements, because mypy does not follow the platform inside an expression.
if sys.platform == "win32":
    # Windows sends the signal to a whole group, and this process is not part of the new one.
    NEW_GROUP = subprocess.CREATE_NEW_PROCESS_GROUP
    STOP = signal.CTRL_BREAK_EVENT
else:
    NEW_GROUP = 0
    STOP = signal.SIGTERM


def command(settings: dict[str, str], log: Path) -> subprocess.Popen[bytes]:
    clean = {name: value for name, value in os.environ.items() if not name.startswith("FRAUD_API_")}
    with log.open("wb") as output:
        return subprocess.Popen(
            [sys.executable, "-m", "fraud_platform.serving"],
            env={**clean, **settings},
            stdout=output,
            stderr=output,
            creationflags=NEW_GROUP,
        )


def test_stop_answers_what_was_accepted(
    package: tuple[Path, str], feast: FakeFeast, tmp_path: Path
) -> None:
    released = threading.Event()

    def hold(body: dict[str, Any]) -> object:
        released.wait(20)
        return body

    with socket.create_server(("127.0.0.1", 0)) as free:
        port = free.getsockname()[1]
    log = tmp_path / "log"
    process = command(environment(package, feast.address, port=port, drain_seconds=2), log)
    try:
        with (
            httpx.Client(
                base_url=f"http://127.0.0.1:{port}", headers={"X-API-Key": KEY}, timeout=30
            ) as client,
            ThreadPoolExecutor(1) as caller,
        ):

            def is_ready() -> bool:
                assert process.poll() is None, log.read_text(encoding="utf-8")
                try:
                    return client.get("/readyz").is_success
                except httpx.TransportError:
                    return False

            wait_for(is_ready, 60)
            assert_error(
                client.post(f"{PATH}?SECRET=1", json={"SECRET": 1}), 422, "invalid_request"
            )
            assert_error(client.get("/SECRET"), 404, "not_found")
            feast.edit = hold
            accepted = caller.submit(client.post, PATH, json=GOOD)
            wait_for(lambda: feast.calls)
            process.send_signal(STOP)
            # The caller finds out while the service still answers.
            wait_for(lambda: client.get("/readyz").status_code == 503)
            assert_error(client.get("/readyz"), 503, "not_ready")
            # The wait for the end is longer than the one for the callers to leave.
            time.sleep(2.5)
            assert process.poll() is None
            released.set()
            assert accepted.result().status_code == 200
        process.wait(20)
    finally:
        process.kill()
        process.wait()
    text = log.read_text(encoding="utf-8")
    for secret in ("SECRET", KEY, GOOD["transaction_id"], GOOD["time"]):
        assert secret not in text
    lines = [json.loads(line) for line in text.splitlines()]
    ready = next(line for line in lines if line["message"] == "The model is ready")
    assert (ready["model_version"], ready["digest"]) == (7, package[1])
    assert (ready["level"], ready["logger"]) == ("INFO", "fraud_platform.serving.scorer")
    assert datetime.fromisoformat(ready["time"]).tzinfo is not None
    assert ready["load_seconds"] > 0
    assert ready["warm_up_seconds"] > 0
    last = [line for line in lines if line["message"] == "Request"][-1]
    assert (last["route"], last["status"], last["caller"]) == (PATH, 200, "console")
    # It waited for the store all that time.
    assert last["milliseconds"] > 2500


@pytest.mark.parametrize("problem", ["digest", "score", "decision", "setting"])
def test_service_that_cannot_work_ends_with_an_error(
    package: tuple[Path, str], tmp_path: Path, problem: str
) -> None:
    if problem == "score":
        folder = tmp_path / "wrong"
        package = folder, write_small_package(folder, wrong_by=1e-5)
    if problem == "decision":
        # The score is close enough, and still falls on the other side of a threshold.
        limit = read_package(*package).reference_score + 5e-7
        folder = tmp_path / "wrong"
        policy = DecisionPolicy(review=limit, decline=1.0)
        package = folder, write_small_package(folder, policy, wrong_by=5e-7)
    changes: dict[str, dict[str, object]] = {
        "digest": {"digest": "e" * 64},
        "score": {},
        "decision": {},
        "setting": {"keys": "SECRET"},
    }
    log = tmp_path / "log"
    # A long time to leave, which a service that was never ready must not wait for.
    settings = environment(package, "http://127.0.0.1:9", drain_seconds=300, **changes[problem])
    process = command(settings, log)
    try:
        assert process.wait(60) == 1
    finally:
        process.kill()
        process.wait()
    text = log.read_text(encoding="utf-8")
    expected = {
        "digest": "The package has the model",
        "score": "score of the reference transaction is not the expected one",
        "decision": "decision of the reference transaction is not the expected one",
        "setting": "FRAUD_API_KEYS",
    }
    assert expected[problem] in text
    assert "SECRET" not in text
    assert "The model is ready" not in text


def test_a_warning_of_a_library_is_one_line_of_the_log() -> None:
    """They can come in the middle of a prediction, and their text can have data."""
    code = (
        "import warnings\n"
        "from fraud_platform.serving import __main__ as service\n"
        "def read(_):\n"
        "    warnings.warn('SECRET\\nSECRET', UserWarning)\n"
        "    raise service.SettingsError('the end')\n"
        "service.read_settings = read\n"
        "service.main()\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert result.returncode == 1
    warning, end = [json.loads(line) for line in result.stderr.splitlines()]
    assert (warning["level"], warning["warning"]) == ("WARNING", "UserWarning")
    assert warning["where"] == "<string>:4"
    assert end["message"] == "the end"
    assert "SECRET" not in result.stderr
