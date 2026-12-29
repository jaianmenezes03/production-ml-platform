"""Starts and stops the service in its container, one process for each case of `benchmark_service`.

The container is ready before the load of the machine is read, and this waits almost for free. It
imports only the standard library, because its memory counts in the limit of the container.
"""

import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

PORT = 9000
SERVER = Path(__file__).with_name("benchmark_server.py")
STOP_SECONDS = 30


class Control(BaseHTTPRequestHandler):
    """`POST /<version>` starts one, after stopping the last. `DELETE /` only stops it."""

    process: subprocess.Popen[bytes] | None = None

    def do_POST(self) -> None:
        self._stop()
        Control.process = subprocess.Popen([sys.executable, str(SERVER), self.path[1:]])
        self._answer()

    def do_DELETE(self) -> None:
        self._stop()
        self._answer()

    def _stop(self) -> None:
        if Control.process is not None:
            Control.process.terminate()
            Control.process.wait(STOP_SECONDS)
            Control.process = None

    def _answer(self) -> None:
        self.send_response(204)
        self.end_headers()

    def log_message(self, format: str, *args: object) -> None:
        pass


if __name__ == "__main__":
    # Only the address of the container in the network of the private stack.
    HTTPServer((socket.gethostname(), PORT), Control).serve_forever()
