"""How the tests reach the monitoring services, and a private copy that they can break."""

import subprocess
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx

import monitoring_stack

ROOT = Path(__file__).parents[2]
CLICKHOUSE = "http://127.0.0.1:8123"
SECONDS = 15.0
SHARED = ("docker", "compose", "--profile", "monitoring")
# A copy with free ports, passwords of its own and a health check that notices sooner.
PRIVATE = """
services:
  postgres:
    ports: !override ["127.0.0.1::5432"]
    healthcheck: &quick {{interval: 1s, retries: 2, start_period: 120s, start_interval: 1s}}
  clickhouse:
    ports: !override ["127.0.0.1::8123"]
    healthcheck: *quick
  prometheus:
    ports: !override ["127.0.0.1::9090"]
    healthcheck: *quick
secrets:
  clickhouse-users:
    file: {folder}/clickhouse-users.xml
"""


def docker(*command: str, text: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, input=text, capture_output=True, encoding="utf-8", timeout=200, check=False
    )


def succeeded(*command: str, text: str | None = None) -> str:
    result = docker(*command, text=text)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def ask_clickhouse(
    user: str, password: str, query: str, body: bytes = b"", address: str = CLICKHOUSE
) -> httpx.Response:
    headers = {"X-ClickHouse-User": user, "X-ClickHouse-Key": password}
    return httpx.post(
        address, params={"query": query}, headers=headers, content=body, timeout=SECONDS * 4
    )


def ask_postgres(
    user: str,
    password: str,
    query: str,
    database: str = "monitoring",
    compose: tuple[str, ...] = SHARED,
) -> subprocess.CompletedProcess[str]:
    """By the name of the service, so it enters from the network and not from inside."""
    return docker(
        *compose,
        *("exec", "-T", "-e", f"PGPASSWORD={password}", "postgres", "psql", "-qAtX"),
        *("-v", "ON_ERROR_STOP=1", f"host=postgres user={user} dbname={database}"),
        text=query,
    )


@contextmanager
def private_copy(folder: Path) -> Iterator[tuple[str, ...]]:
    """The command of a copy of the services, which is deleted with its data at the end."""
    extra = folder / "private.yaml"
    extra.write_text(PRIVATE.format(folder=folder.as_posix()), encoding="utf-8")
    project = f"fraud-monitoring-{uuid.uuid4().hex}"
    files = ("-f", str(ROOT / "compose.yaml"), "-f", str(extra))
    compose = ("docker", "compose", "--profile", "monitoring", "-p", project, *files)
    try:
        monitoring_stack.start(compose, folder)
        yield compose
    finally:
        succeeded(*compose, "down", "--volumes", "--timeout", "2")
