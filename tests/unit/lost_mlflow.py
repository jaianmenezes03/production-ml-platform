"""A real MLflow server behind a door that can close in the middle of a command."""

import http.client
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

START_SECONDS = 120
# Of one connection, so they are not passed on.
HOP_HEADERS = {"connection", "keep-alive", "transfer-encoding", "content-length"}


class Door:
    """Passes every request on until it closes. Then nobody gets an answer."""

    def __init__(self, port: int) -> None:
        self._target = port
        self._lock = threading.Lock()
        self._last: str | None = None
        self._closed = False
        self.passed: list[str] = []
        door = self

        class Handler(BaseHTTPRequestHandler):
            def _pass_on(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if not door._opens(f"{self.command} {self.path.partition('?')[0]}"):
                    self.close_connection = True
                    return
                connection = http.client.HTTPConnection("127.0.0.1", door._target, timeout=30)
                try:
                    headers = {
                        k: v for k, v in self.headers.items() if k.lower() not in HOP_HEADERS
                    }
                    connection.request(self.command, self.path, body, headers)
                    answer = connection.getresponse()
                    content = answer.read()
                finally:
                    connection.close()
                self.send_response(answer.status)
                for name, value in answer.getheaders():
                    if name.lower() not in HOP_HEADERS:
                        self.send_header(name, value)
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def do_GET(self) -> None:
                self._pass_on()

            def do_POST(self) -> None:
                self._pass_on()

            def do_PUT(self) -> None:
                self._pass_on()

            def do_PATCH(self) -> None:
                self._pass_on()

            def do_DELETE(self) -> None:
                self._pass_on()

            def log_message(self, format: str, *arguments: object) -> None: ...

        self._listener = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._listener.daemon_threads = True
        threading.Thread(target=self._listener.serve_forever, daemon=True).start()

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self._listener.server_port}"

    def open(self, until: str | None = None) -> None:
        """`until` is a part of the first request without an answer, as `POST /path`."""
        with self._lock:
            self._last, self._closed = until, False
            self.passed.clear()

    def close(self) -> None:
        with self._lock:
            self._closed = True

    @property
    def is_closed(self) -> bool:
        return self._closed

    def stop(self) -> None:
        self._listener.shutdown()
        self._listener.server_close()

    def _opens(self, request: str) -> bool:
        with self._lock:
            if self._last is not None and self._last in request:
                self._closed = True
            if self._closed:
                return False
            self.passed.append(request)
            return True


@contextmanager
def mlflow_server(folder: Path) -> Iterator[Door]:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    command = [
        *(sys.executable, "-m", "mlflow", "server", "--host", "127.0.0.1", "--port", str(port)),
        *(
            "--workers",
            "1",
            "--backend-store-uri",
            f"sqlite:///{(folder / 'mlflow.db').as_posix()}",
        ),
        *("--artifacts-destination", (folder / "artifacts").as_uri()),
    ]
    with (folder / "server.log").open("wb") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, cwd=folder)
        door = Door(port)
        try:
            _wait_until_ready(process, port, folder / "server.log")
            yield door
        finally:
            door.stop()
            _end(process)


def _wait_until_ready(process: "subprocess.Popen[bytes]", port: int, log: Path) -> None:
    limit = time.monotonic() + START_SECONDS
    while time.monotonic() < limit and process.poll() is None:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=2).is_success:
                return
        except httpx.HTTPError:
            time.sleep(0.3)
    raise RuntimeError(f"MLflow did not start: {log.read_text(encoding='utf-8', errors='replace')}")


def _end(process: "subprocess.Popen[bytes]") -> None:
    # The server has children, which would keep the port and the files of the store.
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False
        )
    else:
        process.terminate()
    process.wait(timeout=30)
