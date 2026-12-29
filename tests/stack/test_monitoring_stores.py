"""The services of the profile `monitoring`, started by `poe monitoring`."""

import hashlib
import json
import socket
import struct
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import httpx
import numpy as np
import pytest

import monitoring_stack

pytestmark = pytest.mark.monitoring

ROOT = Path(__file__).parents[2]
CLICKHOUSE = "http://127.0.0.1:8123"
PROMETHEUS = "http://127.0.0.1:9090"
SECONDS = 15.0
HASHES = "/run/secrets/clickhouse-users.xml"
ROWS, BATCHES, COLUMNS = 10_000, 100, 20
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


@pytest.fixture(scope="module")
def passwords() -> monitoring_stack.Passwords:
    return monitoring_stack.read_passwords()


def test_each_user_enters_only_with_its_password(passwords: monitoring_stack.Passwords) -> None:
    for user, password in passwords["clickhouse"].items():
        answer = ask_clickhouse(user, password, "SELECT currentUser()")
        assert (answer.status_code, answer.text.strip()) == (200, user)
        for wrong in ("", "wrong"):
            assert ask_clickhouse(user, wrong, "SELECT 1").status_code == 403
    for user, password in passwords["postgres"].items():
        assert ask_postgres(user, password, "SELECT current_user").stdout.strip() == user
        for wrong in ("", "wrong"):
            assert ask_postgres(user, wrong, "SELECT 1").returncode != 0


def test_the_users_without_a_password_do_not_enter_from_the_network() -> None:
    for user in ("default", "health"):
        answer = ask_clickhouse(user, "", "SELECT 1")
        # Without a password, 401 asks for one. The user does not exist for this address.
        assert answer.status_code in (401, 403)
        assert "Authentication failed" in answer.text
    refused = ask_postgres("postgres", "", "SELECT 1")
    assert refused.returncode != 0
    assert "pg_hba.conf rejects connection" in refused.stderr


def test_only_the_migrations_can_create(passwords: monitoring_stack.Passwords) -> None:
    name = f"check_{uuid.uuid4().hex}"
    create = f"CREATE DATABASE {name}"
    for user in ("ingestion", "monitoring"):
        refused = ask_clickhouse(user, passwords["clickhouse"][user], create)
        assert "ACCESS_DENIED" in refused.text
    admin = passwords["clickhouse"]["migrations"]
    assert ask_clickhouse("migrations", admin, create).status_code == 200
    assert ask_clickhouse("migrations", admin, f"DROP DATABASE {name}").status_code == 200

    for user in ("monitoring", "approver"):
        password = passwords["postgres"][user]
        for query in (f"CREATE SCHEMA {name}", f"CREATE TABLE public.{name} ()"):
            assert "permission denied" in ask_postgres(user, password, query).stderr
        assert ask_postgres(user, password, "SELECT 1", database="postgres").returncode != 0
    script = f"BEGIN; CREATE SCHEMA {name}; ROLLBACK;"
    done = ask_postgres("migrations", passwords["postgres"]["migrations"], script)
    assert done.returncode == 0, done.stderr


def test_postgres_searches_vectors_and_answers_on_its_port(
    passwords: monitoring_stack.Passwords,
) -> None:
    password = passwords["postgres"]["monitoring"]
    found = ask_postgres("monitoring", password, "SELECT '[0,3]'::vector <-> '[4,0]'::vector")
    assert found.stdout.strip() == "5"
    with socket.create_connection(("127.0.0.1", 5432), timeout=SECONDS) as connection:
        # The request for TLS of the protocol. The server has none, so it says no.
        connection.sendall(struct.pack("!ii", 8, 80877103))
        assert connection.recv(1) == b"N"


def test_clickhouse_uses_the_settings_of_the_repository(
    passwords: monitoring_stack.Passwords,
) -> None:
    def value(query: str) -> str:
        answer = ask_clickhouse("migrations", passwords["clickhouse"]["migrations"], query)
        assert answer.status_code == 200, answer.text
        return answer.text.strip()

    setting = "SELECT value FROM system.server_settings WHERE name = 'max_server_memory_usage'"
    assert value(setting) == "3400000000"
    assert value("SELECT getSetting('max_memory_usage')") == "1500000000"
    value("SYSTEM FLUSH LOGS")
    # The other tables of `system` show the state of the server and keep nothing.
    kept = "SELECT name FROM system.tables WHERE database = 'system' AND engine LIKE '%MergeTree'"
    assert value(kept) == ""


def test_prometheus_keeps_a_metric_sent_with_opentelemetry() -> None:
    name = f"check_{uuid.uuid4().hex}"
    point = {"timeUnixNano": str(time.time_ns()), "asDouble": 7.5}
    metric = {"name": name, "gauge": {"dataPoints": [point]}}
    service = {"key": "service.name", "value": {"stringValue": "stack-check"}}
    body = {
        "resourceMetrics": [
            {"resource": {"attributes": [service]}, "scopeMetrics": [{"metrics": [metric]}]}
        ]
    }
    sent = httpx.post(f"{PROMETHEUS}/api/v1/otlp/v1/metrics", json=body, timeout=SECONDS)
    assert sent.status_code == 200, sent.text
    query = {"query": name}
    found = httpx.get(f"{PROMETHEUS}/api/v1/query", params=query, timeout=SECONDS).json()
    (series,) = found["data"]["result"]
    assert series["metric"]["job"] == "stack-check"
    assert series["value"][1] == "7.5"


def test_the_normal_load_stays_inside_the_limits(passwords: monitoring_stack.Passwords) -> None:
    """A million events in batches of 10,000, with a query after every ten, and 1,000 vectors."""
    admin = passwords["clickhouse"]["migrations"]

    def clickhouse(query: str, body: bytes = b"") -> str:
        answer = ask_clickhouse("migrations", admin, query, body)
        assert answer.status_code == 200, answer.text
        return answer.text.strip()

    columns = ", ".join(f"feature_{number} Float64" for number in range(COLUMNS))
    drop = "DROP TABLE IF EXISTS default.normal_load"
    clickhouse(drop)
    clickhouse(
        f"CREATE TABLE default.normal_load (id UUID DEFAULT generateUUIDv4(), {columns}) "
        "ENGINE = MergeTree ORDER BY id"
    )
    count = "SELECT uniqExact(id) FROM default.normal_load"
    slices = "SELECT * EXCEPT (id) APPLY (x -> quantile(0.95)(x)) FROM default.normal_load"
    try:
        values = np.random.default_rng(0)
        for batch in range(1, BATCHES + 1):
            rows = values.random((ROWS, COLUMNS)).astype("<f8").tobytes()
            clickhouse("INSERT INTO default.normal_load (* EXCEPT (id)) FORMAT RowBinary", rows)
            if batch % 10 == 0:
                assert clickhouse(count) == str(ROWS * batch)
                assert len(clickhouse(slices).split()) == COLUMNS
    finally:
        clickhouse(drop)

    script = (
        "CREATE TEMP TABLE memory AS SELECT n, (SELECT array_agg(random()) "
        "FROM generate_series(1, 384) WHERE n > 0)::vector(384) AS v "
        "FROM generate_series(1, 1000) n;"
        "SELECT count(*) FROM (SELECT a.n FROM memory a, memory b ORDER BY a.v <=> b.v) x;"
    )
    found = ask_postgres("migrations", passwords["postgres"]["migrations"], script)
    assert found.stdout.strip() == "1000000", found.stderr

    for container in succeeded(*SHARED, "ps", "-q", *monitoring_stack.SERVICES).split():
        state = json.loads(succeeded("docker", "inspect", container))[0]
        assert not state["State"]["OOMKilled"]
        assert state["RestartCount"] == 0
        assert state["HostConfig"]["Memory"] > 0


def test_no_password_is_in_a_container_an_image_or_a_log(
    passwords: monitoring_stack.Passwords,
) -> None:
    hidden = [password for users in passwords.values() for password in users.values()]
    postgres = passwords["postgres"]["monitoring"]
    clickhouse = passwords["clickhouse"]["monitoring"]
    # Mistakes that could write a password in a log.
    assert ask_postgres("monitoring", postgres, f"SELECT '{postgres}'::int").returncode
    assert ask_postgres("monitoring", postgres, f"ALTER ROLE x PASSWORD '{postgres}'").returncode
    assert ask_postgres("approver", postgres, "SELECT 1").returncode
    assert ask_clickhouse("ingestion", clickhouse, "SELECT 1").status_code == 403

    containers = succeeded(*SHARED, "ps", "-q", *monitoring_stack.SERVICES).split()
    assert len(containers) == len(monitoring_stack.SERVICES)
    shown = succeeded("docker", "inspect", *containers)
    for container in containers:
        image = json.loads(succeeded("docker", "inspect", container))[0]["Image"]
        shown += succeeded("docker", "image", "inspect", image)
        shown += succeeded("docker", "history", "--no-trunc", image)
        logs = docker("docker", "logs", container)
        assert logs.returncode == 0
        assert logs.stdout + logs.stderr
        shown += logs.stdout + logs.stderr
    assert not [password for password in hidden if password in shown]
    # The container of ClickHouse sees the hashes and nothing else.
    seen = succeeded(*SHARED, "exec", "-T", "clickhouse", "cat", HASHES)
    assert not [password for password in hidden if password in seen]
    assert hashlib.sha256(clickhouse.encode()).hexdigest() in seen


@pytest.fixture(scope="module")
def private(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[tuple[str, ...], Path]]:
    folder = tmp_path_factory.mktemp("monitoring")
    extra = folder / "private.yaml"
    extra.write_text(PRIVATE.format(folder=folder.as_posix()), encoding="utf-8")
    project = f"fraud-monitoring-{uuid.uuid4().hex}"
    files = ("-f", str(ROOT / "compose.yaml"), "-f", str(extra))
    compose = ("docker", "compose", "--profile", "monitoring", "-p", project, *files)
    try:
        monitoring_stack.start(compose, folder)
        yield compose, folder
    finally:
        succeeded(*compose, "down", "--volumes", "--timeout", "2")


def wait_for_health(container: str, expected: str) -> None:
    limit = time.monotonic() + 60
    while True:
        health = succeeded("docker", "inspect", "-f", "{{.State.Health.Status}}", container)
        if health == expected:
            return
        assert time.monotonic() < limit, f"it is {health} and not {expected}"
        time.sleep(0.5)


@pytest.mark.parametrize("service", monitoring_stack.SERVICES)
def test_a_service_that_does_not_answer_is_unhealthy(
    private: tuple[tuple[str, ...], Path], service: str
) -> None:
    compose, _ = private
    container = succeeded(*compose, "ps", "-q", service)
    wait_for_health(container, "healthy")
    # The process is still there and its port is open, so only a check that uses it notices.
    succeeded("docker", "kill", "--signal", "STOP", container)
    wait_for_health(container, "unhealthy")
    succeeded("docker", "kill", "--signal", "CONT", container)
    wait_for_health(container, "healthy")


def test_prometheus_that_stores_nothing_new_is_unhealthy(
    private: tuple[tuple[str, ...], Path],
) -> None:
    compose, folder = private
    extra = folder / "no-metrics.yaml"
    extra.write_text(
        "services:\n  prometheus:\n    configs: !override\n      - source: empty\n"
        "        target: /etc/prometheus/prometheus.yml\n"
        "configs:\n  empty:\n    file: " + (folder / "empty.yml").as_posix() + "\n",
        encoding="utf-8",
    )
    (folder / "empty.yml").write_text("scrape_configs: []\n", encoding="utf-8")
    succeeded(*compose, "-f", str(extra), "up", "--detach", "prometheus")
    container = succeeded(*compose, "ps", "-q", "prometheus")
    # The last value is 30 seconds old before the check can notice.
    limit = time.monotonic() + 60
    while docker("docker", "exec", container, "sh", "-c", check_of("prometheus")).returncode == 0:
        assert time.monotonic() < limit, "the check never failed"
        time.sleep(1)
    ready = ["wget", "-qO-", "http://127.0.0.1:9090/-/healthy"]
    assert "Healthy" in succeeded("docker", "exec", container, *ready)


def check_of(service: str) -> str:
    services = json.loads(succeeded(*SHARED, "config", "--format", "json"))["services"]
    command: str = services[service]["healthcheck"]["test"][1]
    return command


def test_starting_again_keeps_the_data_and_accepts_new_passwords(
    private: tuple[tuple[str, ...], Path],
) -> None:
    compose, folder = private
    old = monitoring_stack.read_passwords(folder)
    made = ask_postgres(
        "migrations", old["postgres"]["migrations"], "CREATE TABLE kept ()", compose=compose
    )
    assert made.returncode == 0, made.stderr

    monitoring_stack.start(compose, folder)
    assert monitoring_stack.read_passwords(folder) == old

    (folder / "passwords.json").unlink()
    monitoring_stack.start(compose, folder)
    new = monitoring_stack.read_passwords(folder)
    query = "SELECT count(*) FROM pg_tables WHERE tablename = 'kept'"
    kept = ask_postgres("migrations", new["postgres"]["migrations"], query, compose=compose)
    assert kept.stdout.strip() == "1", kept.stderr
    refused = ask_postgres("migrations", old["postgres"]["migrations"], query, compose=compose)
    assert refused.returncode != 0

    address = f"http://{succeeded(*compose, 'port', 'clickhouse', '8123')}"

    def status(passwords: monitoring_stack.Passwords) -> int:
        password = passwords["clickhouse"]["ingestion"]
        return ask_clickhouse("ingestion", password, "SELECT 1", address=address).status_code

    # ClickHouse looks at the file every few seconds.
    limit = time.monotonic() + 30
    while status(new) != 200:
        assert time.monotonic() < limit, "ClickHouse never accepted the new password"
        time.sleep(0.5)
    assert status(old) == 403
