"""PostgreSQL and ClickHouse for the benchmark, each one in a private copy of its service."""

import http.client
import json
import re
import socket
import subprocess
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol, Self, cast
from urllib.parse import urlencode
from uuid import UUID, uuid4

import psycopg
import yaml
from psycopg import sql

import monitoring_stack
from benchmark_database_report import Case, Database, Plan, Query, Settings, Table
from benchmark_database_rows import FEATURES, MODEL, TABLES
from benchmark_model import output_of
from fraud_platform.features.schema import CATEGORIES, CATEGORY
from fraud_platform.monitoring.storage.migration_files import read_migrations

ROOT = Path(__file__).parents[1]
SQL = ROOT / "benchmarks" / "databases"
USER = "migrations"
# The longest that a query can take. It is the limit of configs/clickhouse/users.yaml.
QUERY_SECONDS = 60
START_SECONDS, SETTLE_SECONDS = 180.0, 900.0
PORTS = {"postgres": 5432, "clickhouse": 8123}
VOLUMES = {"postgres": "/var/lib/postgresql", "clickhouse": "/var/lib/clickhouse"}
# In the partitioned tables of the benchmark. Without it, FINAL reads all the months together.
CLICKHOUSE_SETTINGS = {"do_not_merge_across_partitions_select_final": "1"}
OVERRIDE = """
services:
  postgres:
    command: !override {command}
    ports: !override ["127.0.0.1:{postgres}:5432"]
    cpus: {cpus}
    mem_limit: {memory}m
    memswap_limit: {memory}m
    shm_size: 1g
  clickhouse:
    ports: !override ["127.0.0.1:{clickhouse}:8123"]
    cpus: {cpus}
    mem_limit: {memory}m
    memswap_limit: {memory}m
secrets:
  clickhouse-users:
    file: {folder}/clickhouse-users.xml
"""
USAGE = "/sys/fs/cgroup/cpu.stat"
WATCH = "while :; do grep -E '^(anon|shmem) ' /sys/fs/cgroup/memory.stat; echo; sleep 1; done"
# `dd` asks the system to forget each file. The disk of Windows under Docker can still have it.
FORGET = "sync; find {} -type f -exec dd if='{{}}' iflag=nocache count=0 status=none ';'"
TIME = re.compile(r"\d{4}-\d\d-\d\d( \d\d:\d\d:\d\d(\.\d+)?)?")
Answer = list[tuple[Any, ...]]
NEW_ROWS = "CREATE TEMP TABLE IF NOT EXISTS {new} (LIKE {table}) ON COMMIT DELETE ROWS"
KEEP_ROWS = "INSERT INTO {table} SELECT * FROM {new} ON CONFLICT DO NOTHING"
POSTGRES_SIZE = """
SELECT
    coalesce(sum(pg_table_size(relid)), pg_table_size(%(table)s::regclass))::bigint,
    coalesce(sum(pg_indexes_size(relid)), pg_indexes_size(%(table)s::regclass))::bigint
FROM pg_partition_tree(%(table)s::regclass)
WHERE isleaf
"""
CLICKHOUSE_SIZE = """
SELECT sum(bytes_on_disk), sum(secondary_indices_compressed_bytes + primary_key_size)
FROM system.parts
WHERE active AND database = {place:String} AND table = {name:String}
"""
CLICKHOUSE_INSERT = """
INSERT INTO {place}.{table} ({names}) SELECT {values} FROM input('{source}') FORMAT CSV
"""


class QueryError(Exception):
    """The code that the database gave. Never its text, which can have a value of a row."""


class StoreError(Exception):
    """The benchmark cannot go on."""


class Client(Protocol):
    def ask(self, case: Case, parameters: Mapping[str, Any]) -> Answer: ...

    def close(self) -> None: ...


def postgres_settings(settings: Settings) -> dict[str, str]:
    """What the documentation of PostgreSQL says for a server with this memory and an SSD."""
    memory, cpus = settings.memory_mb, max(int(settings.cpus), 1)
    return {
        "shared_buffers": f"{memory // 4}MB",
        "effective_cache_size": f"{memory * 3 // 4}MB",
        "maintenance_work_mem": f"{memory // 16}MB",
        "work_mem": f"{memory // 128}MB",
        "max_wal_size": "8GB",
        "checkpoint_timeout": "15min",
        "random_page_cost": "1.1",
        "max_parallel_workers": str(cpus),
        "max_parallel_workers_per_gather": str(cpus),
        "statement_timeout": f"{QUERY_SECONDS}s",
        "timezone": "UTC",
    }


def read_queries(database: Database, edges: Mapping[str, Sequence[float]]) -> dict[Query, str]:
    text = (SQL / f"{database}-queries.sql").read_text(encoding="utf-8")
    parts = re.split(r"^-- name: (\w+)\n", text, flags=re.M)[1:]
    distribution, differences = feature_columns(database, edges)
    return {
        cast(Query, name): query.strip()
        .removesuffix(";")
        .replace("{distribution}", distribution)
        .replace("{differences}", differences)
        for name, query in zip(parts[::2], parts[1::2], strict=True)
    }


def feature_columns(database: Database, edges: Mapping[str, Sequence[float]]) -> tuple[str, str]:
    """How many rows are under each edge, and how many are different from the batch."""
    is_postgres = database == "postgres"
    plain, joined = ("", "p.") if is_postgres else ("features.", "p.features.")

    def count(condition: str) -> str:
        return f"count(*) FILTER (WHERE {condition})" if is_postgres else f"countIf({condition})"

    distribution = [count(f"{plain}{CATEGORY} = '{name}'") for name in CATEGORIES]
    differences = []
    for name in FEATURES:
        ours, batch = f"{joined}{name}", f"b.{name}"
        if name == CATEGORY:
            differences.append(count(f"{ours} <> {batch}"))
            continue
        distribution += [f"count({plain}{name})", f"avg({plain}{name})"]
        distribution += [count(f"{plain}{name} < {edge!r}") for edge in edges[name]]
        differences.append(
            count(
                f"({ours} IS NULL) <> ({batch} IS NULL) OR abs({ours} - {batch}) > 0.000001",
            )
        )
    return ",\n    ".join(distribution), ",\n    ".join(differences)


def values_of(query: Query, found: Mapping[str, Any]) -> dict[str, Any]:
    """The parameters of one query, from a line of `Rows.parameters`."""
    if query in ("scores_by_hour", "service_against_batch"):
        return {"model": MODEL, **found["week"]}
    if query == "feature_distribution":
        return {"model": MODEL, **found["month"]}
    if query == "predictions_with_labels":
        return {"model": MODEL, **found["month"], "known": found["known"]}
    names = {
        "delay_of_last_hour": "since",
        "one_transaction": "transaction",
        "latest_of_card": "card",
    }
    return {names[query]: found[names[query]]} if query in names else {}


def plain(value: object) -> object:
    """The same value for both databases. ClickHouse gives text for times and ids."""
    if isinstance(value, list | tuple):
        return tuple(plain(one) for one in value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, str) and TIME.fullmatch(value):
        value = datetime.fromisoformat(value)
    if isinstance(value, datetime):
        return value.astimezone(UTC).replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    return value


def is_same(first: object, second: object) -> bool:
    """Whole numbers have to be equal. The order of a sum can change the last digits of a float."""
    if isinstance(first, tuple) and isinstance(second, tuple):
        return len(first) == len(second) and all(map(is_same, first, second))
    if isinstance(first, float) or isinstance(second, float):
        if not isinstance(first, int | float) or not isinstance(second, int | float):
            return False
        return abs(first - second) <= 1e-9 * max(1.0, abs(first), abs(second))
    return bool(first == second)


def same_answers(first: Answer, second: Answer) -> bool:
    """In any order, because the databases sort a category in different ways."""

    def ordered(answer: Answer) -> list[Any]:
        return sorted((plain(row) for row in answer), key=repr_of_exact)

    return is_same(tuple(ordered(first)), tuple(ordered(second)))


def repr_of_exact(row: object) -> str:
    values = row if isinstance(row, tuple) else (row,)
    return repr([value for value in values if not isinstance(value, float | tuple)])


def without_ids(plan: str) -> str:
    """A plan has the card and the transaction that it looked for, and a report never has them."""
    plan = re.sub(r"(card_id\s*=\s*)'?\d+'?", r"\1<card>", plan)
    return re.sub(r"\b[0-9a-f]{32}\b", "<transaction>", plan)


class PostgresClient:
    def __init__(self, port: int, password: str, queries: Mapping[Query, str]) -> None:
        self._queries = queries
        self.connection = psycopg.connect(
            host="127.0.0.1",
            port=port,
            user=USER,
            password=password,
            dbname="monitoring",
            connect_timeout=10,
            autocommit=True,
            # Each query is planned for its own period, as a job that runs now and then would do.
            prepare_threshold=None,
        )

    def ask(self, case: Case, parameters: Mapping[str, Any]) -> Answer:
        return self.run(self._queries[case.query], values_of(case.query, parameters))

    def run(self, query: str, values: Mapping[str, Any] | None = None) -> Answer:
        try:
            cursor = self.connection.execute(query.encode(), values)
            return cursor.fetchall() if cursor.description else []
        except psycopg.Error as error:
            raise QueryError(error.sqlstate or type(error).__name__) from None

    def load(self, table: str, content: bytes) -> None:
        """A row that is already there changes nothing."""
        names = {"table": sql.Identifier(table), "new": sql.Identifier(f"new_{table}")}
        with self.connection.transaction(), self.connection.cursor() as cursor:
            cursor.execute(sql.SQL(NEW_ROWS).format(**names))
            with cursor.copy(sql.SQL("COPY {new} FROM STDIN (FORMAT csv)").format(**names)) as copy:
                copy.write(content)
            cursor.execute(sql.SQL(KEEP_ROWS).format(**names))

    def close(self) -> None:
        self.connection.close()


class ClickHouseClient:
    """HTTP from the standard library, because a heavier client would be a part of the times."""

    def __init__(
        self, port: int, password: str, queries: Mapping[Query, str], threads: int
    ) -> None:
        self._queries = queries
        self._http = http.client.HTTPConnection("127.0.0.1", port, timeout=QUERY_SECONDS * 5)
        self._headers = {"X-ClickHouse-User": USER, "X-ClickHouse-Key": password}
        self._settings = CLICKHOUSE_SETTINGS | {"max_threads": str(threads)}
        self.summary: dict[str, str] = {}

    def ask(self, case: Case, parameters: Mapping[str, Any]) -> Answer:
        query = self._queries[case.query]
        return self.run(query, values_of(case.query, parameters), case.second_index)

    def run(
        self, query: str, values: Mapping[str, Any] | None = None, second_index: bool = False
    ) -> Answer:
        options = self._settings | {
            "default_format": "JSONCompactEachRow",
            "output_format_json_quote_64bit_integers": "0",
            # The key of the table is not one of these. They are the ones of clickhouse.sql.
            "use_skip_indexes": str(int(second_index)),
            "use_skip_indexes_if_final": str(int(second_index)),
        }
        text = self._post(options | parameters_of(values or {}), query.encode())
        return [tuple(json.loads(line)) for line in text.splitlines() if line]

    def text(self, query: str, values: Mapping[str, Any], second_index: bool) -> str:
        options = {"default_format": "TSVRaw", "use_skip_indexes": str(int(second_index))}
        options["use_skip_indexes_if_final"] = str(int(second_index))
        return self._post(self._settings | options | parameters_of(values), query.encode()).decode()

    def load(self, table: str, content: bytes) -> None:
        # The default reads a number faster and can miss its last digit.
        options = {"query": insert_of(table), "precise_float_parsing": "1"}
        self._post(options, content)

    def _post(self, options: Mapping[str, str], body: bytes) -> bytes:
        # Without the wait, an error after the first bytes would come with the status 200.
        address = "/?" + urlencode({"wait_end_of_query": "1", **options})
        try:
            self._http.request("POST", address, body, self._headers)
            answer = self._http.getresponse()
            content = answer.read()
        except (OSError, http.client.HTTPException) as error:
            self._http.close()
            raise QueryError(type(error).__name__) from None
        if answer.status != http.client.OK:
            raise QueryError(answer.headers.get("X-ClickHouse-Exception-Code") or "unknown")
        self.summary = json.loads(answer.headers.get("X-ClickHouse-Summary") or "{}")
        return content

    def close(self) -> None:
        self._http.close()


def parameters_of(values: Mapping[str, Any]) -> dict[str, str]:
    return {
        f"param_{name}": f"{value.replace(tzinfo=None):%Y-%m-%d %H:%M:%S.%f}"
        if isinstance(value, datetime)
        else str(value)
        for name, value in values.items()
    }


def clickhouse_columns() -> dict[str, dict[str, str]]:
    """The type of each value that arrives, by table. The features are one column of the table."""
    text = "".join(
        [
            (ROOT / "migrations" / "clickhouse" / "0002_events.sql").read_text(encoding="utf-8"),
            (SQL / "clickhouse.sql").read_text(encoding="utf-8"),
        ]
    )
    found = {}
    for table, body in re.findall(
        r"^CREATE TABLE [\w ]*?\w+\.(\w+)\n\((.*?)^\)", text, re.M | re.S
    ):
        # `arrived_at` comes after the features in the table, and before them in the rows.
        columns = dict(re.findall(r"^ {4}(\w+) ([A-Z][^\n]*?)(?: DEFAULT [^\n]*?)?,?$", body, re.M))
        features = dict(re.findall(r"^ {8}(\w+) ([^\n]*?),?$", body, re.M))
        columns.pop("features", None)
        found[table] = columns | features
    return found


def insert_of(table: str) -> str:
    columns = clickhouse_columns()[table]
    structure = ", ".join(f"{name} {kind}" for name, kind in columns.items())
    place = "evaluation" if table == "batch_features" else "events"
    names = list(columns)
    values = names
    if table == "predictions":
        names = [name for name in names if name not in FEATURES]
        values = [*names, f"tuple({', '.join(FEATURES)})"]
        names = [*names, "features"]
    source = structure.replace("'", "\\'")
    return CLICKHOUSE_INSERT.strip().format(
        place=place, table=table, names=", ".join(names), values=", ".join(values), source=source
    )


def free_port() -> int:
    """Fixed before the start, because Docker would choose another one at each restart."""
    with socket.socket() as found:
        found.bind(("127.0.0.1", 0))
        return int(found.getsockname()[1])


class MemoryWatch:
    """The highest memory of the processes, read inside the container once a second."""

    def __init__(self, container: str) -> None:
        self.peak_mb = 0.0
        self._process = subprocess.Popen(
            ["docker", "exec", container, "sh", "-c", WATCH],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
        )
        self._thread = threading.Thread(target=self._read, daemon=True)

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._process.terminate()
        self._thread.join(10)
        self._process.wait(10)

    def _read(self) -> None:
        total = 0
        for line in self._process.stdout or []:
            if line.strip():
                total += int(line.split()[1])
            else:
                self.peak_mb = max(self.peak_mb, total / 2**20)
                total = 0


@dataclass
class Store:
    """One database, in a container that keeps its data while it is stopped."""

    database: Database
    compose: tuple[str, ...]
    port: int
    password: str
    settings: Settings
    queries: Mapping[Query, str]
    container: str = ""

    def client(self) -> PostgresClient | ClickHouseClient:
        if self.database == "postgres":
            return PostgresClient(self.port, self.password, self.queries)
        threads = max(int(self.settings.cpus), 1)
        return ClickHouseClient(self.port, self.password, self.queries, threads)

    def create(self) -> None:
        """The container, the user and the empty tables."""
        output_of(*self.compose, "up", "--wait", "--wait-timeout", "180", self.database)
        self.container = output_of(*self.compose, "ps", "--quiet", self.database)
        if self.database == "postgres":
            self._administer(monitoring_stack.roles_script(self._passwords()))
            client = self.client()
            client.run((SQL / "postgres.sql").read_text(encoding="utf-8"))
        else:
            client = self.client()
            files = read_migrations(ROOT / "migrations" / "clickhouse")
            statements = [one for file in files for one in file.statements()]
            text = (SQL / "clickhouse.sql").read_text(encoding="utf-8")
            for statement in [*statements, *text.split(";\n")]:
                if statement.strip():
                    client.run(statement)
        client.close()

    def _passwords(self) -> dict[str, str]:
        # Only this user enters. The others exist because the script makes all of them.
        return {name: self.password for name in monitoring_stack.USERS["postgres"]}

    def _administer(self, script: str) -> None:
        command = ("exec", "-T", "postgres", "psql", "-qX", "-v", "ON_ERROR_STOP=1")
        monitoring_stack.run([*self.compose, *command, "-o", "/dev/null"], script)

    def stop(self) -> None:
        output_of("docker", "stop", "--time", "120", self.container)

    def start(self) -> None:
        output_of("docker", "start", self.container)
        limit = time.monotonic() + START_SECONDS
        while True:
            try:
                client = self.client()
                client.ask(Case(query="round_trip"), {})
                client.close()
                return
            except (QueryError, psycopg.Error, OSError):
                if time.monotonic() > limit:
                    raise StoreError(f"{self.database} did not start again") from None
                time.sleep(0.2)

    def forget(self) -> None:
        """Start again with nothing in memory, neither in the database nor in the system."""
        self.stop()
        image = output_of("docker", "inspect", "--format", "{{.Image}}", self.container)
        output_of(
            *("docker", "run", "--rm", "--network", "none", "--volumes-from", self.container),
            *("--user", "0", "--entrypoint", "sh", image),
            *("-c", FORGET.format(VOLUMES[self.database])),
        )
        self.start()

    def name(self) -> str:
        """As `docker stats` shows it."""
        found = output_of("docker", "inspect", "--format", "{{.Name}}", self.container)
        return found.removeprefix("/")

    def free_mb(self) -> int:
        """In the disk of Docker, where the volume is."""
        place = VOLUMES[self.database]
        text = output_of("docker", "exec", self.container, "df", "-Pm", place)
        return int(text.splitlines()[-1].split()[3])

    def cpu_seconds(self) -> float:
        text = output_of("docker", "exec", self.container, "cat", USAGE)
        return int(text.splitlines()[0].split()[1]) / 1e6

    def settle(self) -> None:
        """What each database does by itself after a large load, done now and not during a query."""
        client = self.client()
        if self.database == "postgres":
            client.run("SET statement_timeout = 0")
            client.run("VACUUM (ANALYZE)")
            self._administer("CHECKPOINT;\n")
        else:
            limit = time.monotonic() + SETTLE_SECONDS
            quiet = 0
            while quiet < 3:
                count = client.run("SELECT count() FROM system.merges")[0][0]
                quiet = 0 if count else quiet + 1
                if time.monotonic() > limit:
                    raise StoreError("The merges of ClickHouse did not end")
                time.sleep(1)
        client.close()

    def tables(self) -> list[Table]:
        client = self.client()
        found = []
        for name in sorted(TABLES):
            place = "evaluation" if name == "batch_features" else "events"
            if isinstance(client, PostgresClient):
                count = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(name))
                [(rows,)] = client.run(count.as_string())
                [(data, index)] = client.run(POSTGRES_SIZE, {"table": name})
            else:
                table = {"place": place, "name": name}
                count_rows = "SELECT count() FROM {place:Identifier}.{name:Identifier} FINAL"
                [(rows,)] = client.run(count_rows, table)
                [(every, index)] = client.run(CLICKHOUSE_SIZE, table)
                data = every - index
            found.append(
                Table(
                    name=name,
                    rows=rows,
                    data_mb=round(data / 2**20, 2),
                    index_mb=round(index / 2**20, 2),
                )
            )
        client.close()
        return found

    def plan(self, case: Case, parameters: Mapping[str, Any]) -> Plan:
        client = self.client()
        values = values_of(case.query, parameters)
        query = self.queries[case.query]
        shared = case.model_dump()
        if isinstance(client, PostgresClient):
            # Only this cursor puts the values in the text, which EXPLAIN needs.
            with psycopg.ClientCursor(client.connection) as cursor:
                cursor.execute(b"EXPLAIN (ANALYZE, BUFFERS) " + query.encode(), values)
                lines = cursor.fetchall()
            found = Plan(**shared, text=without_ids("\n".join(line for (line,) in lines)))
        else:
            text = client.text("EXPLAIN indexes = 1 " + query, values, case.second_index)
            client.run(query, values, case.second_index)
            found = Plan(
                **shared,
                text=without_ids(text),
                read_rows=int(client.summary["read_rows"]),
                read_mb=round(int(client.summary["read_bytes"]) / 2**20, 3),
            )
        client.close()
        return found

    def version(self) -> str:
        name = "SHOW server_version" if self.database == "postgres" else "SELECT version()"
        client = self.client()
        [(found,)] = client.run(name)
        client.close()
        return str(found)

    def changed_settings(self) -> dict[str, str]:
        client = self.client()
        if self.database == "postgres":
            rows = client.run(
                "SELECT name, current_setting(name) FROM pg_settings "
                "WHERE source = 'command line' ORDER BY name"
            )
        else:
            rows = client.run(
                "SELECT name, value FROM (SELECT name, value, changed FROM system.server_settings "
                "UNION ALL SELECT name, value, changed FROM system.settings) "
                "WHERE changed ORDER BY name"
            )
        client.close()
        return {str(name): str(value) for name, value in rows}


@contextmanager
def private_stores(
    folder: Path, settings: Settings, edges: Mapping[str, Sequence[float]]
) -> Iterator[dict[Database, Store]]:
    """Both databases, not started yet. They are deleted with their data at the end."""
    passwords = monitoring_stack.write_passwords(folder)
    services = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))["services"]
    command = [str(one) for one in services["postgres"]["command"]]
    for name, value in postgres_settings(settings).items():
        command += ["-c", f"{name}={value}"]
    ports = {name: free_port() for name in PORTS}
    extra = folder / "benchmark.yaml"
    extra.write_text(
        OVERRIDE.format(
            command=json.dumps(command),
            cpus=settings.cpus,
            memory=settings.memory_mb,
            folder=folder.as_posix(),
            **ports,
        ),
        encoding="utf-8",
    )
    project = f"fraud-databases-{uuid4().hex[:12]}"
    files = ("-f", str(ROOT / "compose.yaml"), "-f", str(extra))
    compose = ("docker", "compose", "--profile", "monitoring", "-p", project, *files)
    try:
        yield {
            database: Store(
                database,
                compose,
                ports[database],
                passwords[database][USER],
                settings,
                read_queries(database, edges),
            )
            for database in cast(tuple[Database, ...], ("postgres", "clickhouse"))
        }
    finally:
        output_of(*compose, "down", "--volumes", "--timeout", "2")


def images() -> dict[str, str]:
    services = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))["services"]
    return {name: str(services[name]["image"]) for name in PORTS}
