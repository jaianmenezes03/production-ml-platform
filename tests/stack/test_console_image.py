"""The image of the console, in front of a service that answers with what it received."""

import json
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.stack

ROOT = Path(__file__).parents[2]
KEY = "console-" + "k" * 32
LOCKED = ["--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
PYTHON = (
    "python:3.12-slim-trixie"
    "@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76"
)
ECHO = """
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
class Echo(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        keys = self.headers.get_all("X-API-Key", [])
        answer = json.dumps({"path": self.path, "body": body, "keys": keys}).encode()
        self.send_response(409)
        self.send_header("Retry-After", "7")
        self.send_header("Referrer-Policy", "unsafe-url")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)
HTTPServer(("0.0.0.0", 8000), Echo).serve_forever()
"""
SECURITY = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), geolocation=(), microphone=()",
}
SAME_PAGE = {"Sec-Fetch-Site": "same-origin"}


def assert_secure(response: httpx.Response) -> None:
    for name, value in SECURITY.items():
        assert response.headers.get_list(name) == [value]
    assert "Server" not in response.headers


def output_of(*arguments: str, both: bool = False) -> str:
    result = subprocess.run(
        ["docker", *arguments],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if both else subprocess.PIPE,
        text=True,
        encoding="utf-8",
        timeout=600,
        check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    return result.stdout.strip()


@pytest.fixture(scope="module")
def image() -> Iterator[str]:
    tag = f"fraud-platform/console-test:{uuid.uuid4().hex}"
    output_of("build", "--quiet", "--tag", tag, "frontend")
    yield tag
    output_of("image", "rm", tag)


@pytest.fixture(scope="module")
def console(image: str) -> Iterator[tuple[str, httpx.Client]]:
    """The container and a client of it, with a network and a service of its own."""
    name = f"console-test-{uuid.uuid4().hex}"
    output_of("network", "create", name)
    containers = []
    try:
        service = ["--network", name, "--network-alias", "service", *LOCKED]
        containers.append(output_of("run", "--detach", *service, PYTHON, "python", "-c", ECHO))
        container = output_of(
            *("run", "--detach", *LOCKED, "--network", name, "--publish", "127.0.0.1::8080"),
            *("--env", "FRAUD_CONSOLE_API_URL=http://service:8000"),
            *("--env", f"FRAUD_CONSOLE_API_KEY={KEY}", image),
        )
        containers.append(container)
        address = output_of("port", container, "8080")
        with httpx.Client(base_url=f"http://{address}", timeout=30, trust_env=False) as client:
            wait_until_answered(client)
            yield container, client
    finally:
        for container in containers:
            output_of("rm", "--force", container)
        output_of("network", "rm", name)


def wait_until_answered(client: httpx.Client) -> None:
    """Both of them, because the service can start after the console."""
    limit = time.monotonic() + 60
    while True:
        try:
            if client.post("/api/ready", content="").status_code == 409:
                return
        except httpx.TransportError:
            pass
        assert time.monotonic() < limit, "The console or the service did not start"
        time.sleep(0.2)


def test_the_image_has_only_the_console_and_its_server(image: str) -> None:
    [found] = json.loads(output_of("image", "inspect", image))
    assert found["Config"]["User"] == "65534:65534"
    container = output_of("create", image)
    try:
        listed = subprocess.run(
            ["docker", "export", container], capture_output=True, timeout=60, check=True
        )
        names = subprocess.run(
            ["tar", "-tf", "-"], input=listed.stdout, capture_output=True, timeout=60, check=True
        )
    finally:
        output_of("rm", container)
    files = {name for name in names.stdout.decode().split() if not name.endswith("/")}
    # Docker adds these to every container.
    files -= {".dockerenv", "etc/hostname", "etc/hosts", "etc/mtab", "etc/resolv.conf"}
    files -= {"dev/console"}
    assets = {name for name in files if name.startswith("console/assets/")}
    assert files - assets == {"caddy", "Caddyfile", "console/index.html", "console/icon.svg"}
    assert {name.rsplit(".", 1)[1] for name in assets} <= {"js", "css", "json", "woff2"}


@pytest.mark.parametrize("path", ["/", "/results?split=validation", "/models/versions/1"])
def test_every_address_of_the_console_opens_the_page(
    console: tuple[str, httpx.Client], path: str
) -> None:
    response = console[1].get(path)
    assert response.status_code == 200
    assert '<div id="root">' in response.text
    # An old page would ask for files that the next image does not have.
    assert response.headers["Cache-Control"] == "no-cache"


def test_only_files_that_exist_are_kept_by_the_browser(
    console: tuple[str, httpx.Client],
) -> None:
    client = console[1]
    page = client.get("/").text
    script = page.partition('src="')[2].partition('"')[0]
    found = client.get(script)
    assert found.status_code == 200
    assert found.headers["Content-Type"].startswith("text/javascript")
    assert found.headers["Cache-Control"] == "public, max-age=31536000, immutable"
    missing = client.get("/assets/of-another-image.js")
    assert missing.status_code == 404
    assert "Cache-Control" not in missing.headers


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [("GET", "/", 200), ("GET", "/assets/none.js", 404), ("POST", "/api/v1/predictions", 409)],
)
def test_every_answer_has_the_security_headers_once(
    console: tuple[str, httpx.Client], method: str, path: str, status: int
) -> None:
    response = console[1].request(method, path, content="")
    assert response.status_code == status
    assert_secure(response)


def sent(client: httpx.Client, headers: dict[str, str]) -> dict[str, Any]:
    response = client.post("/api/v1/predictions?a=1", content='{"amount": 12.50}', headers=headers)
    assert response.status_code == 409
    assert response.headers["Retry-After"] == "7"
    assert KEY not in str(response.headers)
    received: dict[str, Any] = response.json()
    assert received["path"] == "/v1/predictions?a=1"
    assert received["body"] == '{"amount": 12.50}'
    return received


def test_only_a_request_of_the_page_gets_the_key(console: tuple[str, httpx.Client]) -> None:
    client = console[1]
    assert sent(client, SAME_PAGE)["keys"] == [KEY]
    # The browser cannot choose another key.
    assert sent(client, {**SAME_PAGE, "X-API-Key": "other"})["keys"] == [KEY]
    for site in ("cross-site", "same-site", "none"):
        assert sent(client, {"Sec-Fetch-Site": site, "X-API-Key": "other"})["keys"] == []
    assert sent(client, {})["keys"] == []


@pytest.mark.parametrize("path", ["/", "/api/v1/predictions"])
def test_another_name_for_this_machine_is_refused(
    console: tuple[str, httpx.Client], path: str
) -> None:
    client = console[1]
    refused = client.post(path, content="", headers={**SAME_PAGE, "Host": "attacker.example"})
    assert refused.status_code == 421
    assert refused.text == ""
    assert_secure(refused)
    assert client.get("/", headers={"Host": "localhost:8080"}).status_code == 200


def test_a_service_that_is_down_leaves_the_page_and_no_key_in_the_log(image: str) -> None:
    container = output_of(
        *("run", "--detach", *LOCKED, "--publish", "127.0.0.1::8080"),
        *("--env", "FRAUD_CONSOLE_API_URL=http://127.0.0.1:9"),
        *("--env", f"FRAUD_CONSOLE_API_KEY={KEY}", image),
    )
    try:
        address = output_of("port", container, "8080")
        with httpx.Client(base_url=f"http://{address}", timeout=30, trust_env=False) as client:
            limit = time.monotonic() + 30
            while True:
                try:
                    assert client.get("/").status_code == 200
                    break
                except httpx.TransportError:
                    assert time.monotonic() < limit, output_of("logs", container, both=True)
                    time.sleep(0.2)
            body = '{"amount": 98765.43}'
            failed = client.post("/api/v1/predictions", content=body, headers=SAME_PAGE)
            # The console reads this status as a service that was not reached.
            assert failed.status_code == 502
            assert_secure(failed)
            assert client.get("/").status_code == 200
        # It is the first process of the container, so it has to handle the signal itself.
        output_of("stop", "--timeout", "30", container)
        assert output_of("inspect", "--format", "{{.State.ExitCode}}", container) == "0"
        log = output_of("logs", container, both=True)
        assert "connection refused" in log
        assert KEY not in log
        assert "98765.43" not in log
    finally:
        output_of("rm", "--force", container)
