import base64
import os
import threading
import traceback
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from mlflow.exceptions import MlflowException

from fraud_platform.registry.server import TrackingUnavailableError, connect, require_server
from fraud_platform.registry.versions import read_version

pytestmark = pytest.mark.slow


@dataclass
class LostServer:
    """Healthy, and then drops every other request. Keeps the credentials it was given."""

    port: int
    health: list[str | None] = field(default_factory=list)
    api: list[str | None] = field(default_factory=list)


@pytest.fixture
def lost_server() -> Iterator[LostServer]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            credentials = self.headers.get("Authorization")
            if self.path != "/health":
                seen.api.append(credentials)
                self.close_connection = True
                return
            seen.health.append(credentials)
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *arguments: object) -> None: ...

    listener = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    listener.daemon_threads = True
    seen = LostServer(listener.server_port)
    threading.Thread(target=listener.serve_forever, daemon=True).start()
    yield seen
    listener.shutdown()
    listener.server_close()


@pytest.fixture(autouse=True)
def environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # Set first and then removed, so that what the code writes is also undone.
    for name in ("MLFLOW_TRACKING_URI", "MLFLOW_TRACKING_USERNAME", "MLFLOW_TRACKING_PASSWORD"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")


def basic(credentials: str) -> str:
    return "Basic " + base64.b64encode(credentials.encode()).decode()


@pytest.mark.parametrize("scheme", ["http", "HTTP", " http", "\nhttp"])
def test_password_is_not_in_the_error_of_a_lost_server(
    lost_server: LostServer, monkeypatch: pytest.MonkeyPatch, scheme: str
) -> None:
    address = f"127.0.0.1:{lost_server.port}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"{scheme}://someone:private%40word@{address}")
    with pytest.raises(MlflowException, match=address) as error:
        read_version(1)
    shown = "".join(traceback.format_exception(error.value))
    assert "private" not in shown
    assert "someone" not in shown
    # The server still gets them, decoded.
    assert lost_server.health == [basic("someone:private@word")]
    assert lost_server.api == [basic("someone:private@word")]


def test_every_connection_sends_the_credentials(
    lost_server: LostServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    address = f"127.0.0.1:{lost_server.port}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"http://someone:private-word@{address}")
    # The second one finds the address without them.
    assert [connect(), connect()] == [f"http://{address}"] * 2
    assert "private-word" not in os.environ["MLFLOW_TRACKING_URI"]
    assert lost_server.health == [basic("someone:private-word")] * 2


def test_credentials_of_the_address_win(
    lost_server: LostServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_USERNAME", "other")
    monkeypatch.setenv("MLFLOW_TRACKING_PASSWORD", "other-word")
    monkeypatch.setenv(
        "MLFLOW_TRACKING_URI", f"http://someone:private-word@127.0.0.1:{lost_server.port}"
    )
    with pytest.raises(MlflowException):
        read_version(1)
    assert lost_server.health == lost_server.api == [basic("someone:private-word")]


def test_server_without_credentials_gets_none(
    lost_server: LostServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"http://127.0.0.1:{lost_server.port}")
    connect()
    assert lost_server.health == [None]
    assert "MLFLOW_TRACKING_PASSWORD" not in os.environ


@pytest.mark.parametrize(
    "address",
    [
        # Characters that end the address when they are not encoded.
        "http://someone:private/word@127.0.0.1:5000",
        "http://someone:private#word@127.0.0.1:5000",
        "http://someone:private?word@127.0.0.1:5000",
        "http://someone:1234/private@127.0.0.1:5000",
        # Python shows the whole address in its own error for these two.
        "http://someone:private\u2100word@127.0.0.1:5000",
        "http://someone:private[word@127.0.0.1:5000",
        "http://someone:word@127.0.0.1:private",
        "http:/someone:private@127.0.0.1:5000",
        "http:someone:private@127.0.0.1:5000",
        "'http://someone:private@127.0.0.1:5000'",
        # MLflow ignores a user or a password that comes alone.
        "http://private@127.0.0.1:5000",
        "http://private:@127.0.0.1:5000",
        "http://:private@127.0.0.1:5000",
    ],
)
def test_unusable_address_is_refused_without_showing_it(address: str) -> None:
    with pytest.raises(
        TrackingUnavailableError, match="MLFLOW_TRACKING_URI cannot be used"
    ) as error:
        require_server(address)
    shown = "".join(traceback.format_exception(error.value, limit=0))
    assert "private" not in shown
    assert "1234" not in shown


def test_user_without_password_in_the_environment_is_not_sent(
    lost_server: LostServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_USERNAME", "someone")
    require_server(f"http://127.0.0.1:{lost_server.port}")
    assert lost_server.health == [None]
