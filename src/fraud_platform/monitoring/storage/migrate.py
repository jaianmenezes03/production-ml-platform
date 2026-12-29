"""Bring PostgreSQL and ClickHouse to the schema of the repository, in one command."""

import argparse
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import psycopg

from fraud_platform.monitoring.storage.migration_files import (
    Applied,
    Migration,
    MigrationError,
    check_repeatable,
    check_transaction,
    pending,
    read_migrations,
)

FOLDER = Path("migrations")
PASSWORDS = Path(".secrets/passwords.json")
USER = "migrations"
SECONDS = 120.0
# Any number, as long as every run uses the same one.
LOCK = 5_706_004
POSTGRES_HISTORY = """
CREATE TABLE IF NOT EXISTS public.migrations (
    version integer PRIMARY KEY,
    name text NOT NULL,
    checksum text NOT NULL,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""
# A row when a file starts and another when it ends, because a kill can leave a part of it done.
CLICKHOUSE_HISTORY = """
CREATE TABLE IF NOT EXISTS default.migrations
(
    version UInt32,
    name String,
    checksum String,
    finished Bool,
    recorded_at DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = MergeTree
ORDER BY (version, recorded_at)
"""


@dataclass(frozen=True)
class Stores:
    """Where the databases are, and the passwords of the user that creates the tables."""

    postgres_port: int
    clickhouse_port: int
    postgres_password: str = field(repr=False)
    clickhouse_password: str = field(repr=False)


@contextmanager
def only_one(stores: Stores) -> Iterator[psycopg.Connection[Any]]:
    """The lock is in PostgreSQL for both, because ClickHouse has none. A kill releases it."""
    with psycopg.connect(
        host="127.0.0.1",
        port=stores.postgres_port,
        user=USER,
        password=stores.postgres_password,
        dbname="monitoring",
        connect_timeout=10,
        options="-c lock_timeout=120s -c statement_timeout=300s",
        autocommit=True,
    ) as connection:
        connection.execute("SELECT pg_advisory_lock(%s)", [LOCK])
        yield connection


def migrate_postgres(connection: psycopg.Connection[Any], migrations: list[Migration]) -> list[str]:
    connection.execute(POSTGRES_HISTORY)
    rows = connection.execute("SELECT version, name, checksum FROM public.migrations").fetchall()
    left = pending(migrations, [Applied(*row) for row in rows])
    for one in left:
        with connection.transaction():
            connection.execute(one.text.encode())
            connection.execute(
                "INSERT INTO public.migrations (version, name, checksum) VALUES (%s, %s, %s)",
                [one.version, one.name, one.checksum],
            )
    return [one.name for one in left]


def ask(client: httpx.Client, query: str, **values: str | int) -> str:
    # Without the wait, an error after the first bytes would come with the status 200.
    parameters = {"wait_end_of_query": 1} | {f"param_{key}": one for key, one in values.items()}
    answer = client.post("/", params=parameters, content=query.encode())
    if answer.status_code != httpx.codes.OK:
        raise MigrationError(f"ClickHouse refused a statement. {answer.text.strip()}")
    return answer.text


def migrate_clickhouse(client: httpx.Client, migrations: list[Migration]) -> list[str]:
    ask(client, CLICKHOUSE_HISTORY)
    rows = ask(
        client,
        "SELECT version, name, checksum, max(finished) AS finished FROM default.migrations "
        "GROUP BY version, name, checksum ORDER BY version FORMAT JSONEachRow",
    )
    left = pending(migrations, [Applied(**json.loads(row)) for row in rows.splitlines()])
    for one in left:
        record(client, one, finished=False)
        for statement in one.statements():
            ask(client, statement)
        record(client, one, finished=True)
    return [one.name for one in left]


def record(client: httpx.Client, migration: Migration, *, finished: bool) -> None:
    ask(
        client,
        "INSERT INTO default.migrations (version, name, checksum, finished) "
        "SELECT {version:UInt32}, {name:String}, {checksum:String}, {finished:Bool}",
        version=migration.version,
        name=migration.name,
        checksum=migration.checksum,
        finished="true" if finished else "false",
    )


def migrate(stores: Stores, folder: Path = FOLDER) -> dict[str, list[str]]:
    """The names of what was applied in each database."""
    # Every file is read and checked before anything changes.
    postgres = read_migrations(folder / "postgres")
    check_transaction(postgres)
    clickhouse = read_migrations(folder / "clickhouse")
    check_repeatable(clickhouse)
    headers = {"X-ClickHouse-User": USER, "X-ClickHouse-Key": stores.clickhouse_password}
    address = f"http://127.0.0.1:{stores.clickhouse_port}"
    with (
        only_one(stores) as connection,
        httpx.Client(base_url=address, headers=headers, timeout=SECONDS) as client,
    ):
        return {
            "PostgreSQL": migrate_postgres(connection, postgres),
            "ClickHouse": migrate_clickhouse(client, clickhouse),
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=FOLDER)
    parser.add_argument("--passwords", type=Path, default=PASSWORDS)
    parser.add_argument("--postgres-port", type=int, default=5432)
    parser.add_argument("--clickhouse-port", type=int, default=8123)
    arguments = parser.parse_args()
    try:
        passwords = json.loads(arguments.passwords.read_text(encoding="utf-8"))
        stores = Stores(
            arguments.postgres_port,
            arguments.clickhouse_port,
            passwords["postgres"][USER],
            passwords["clickhouse"][USER],
        )
        applied = migrate(stores, arguments.folder)
    except (MigrationError, OSError, psycopg.Error, httpx.HTTPError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    for database, names in applied.items():
        sys.stdout.write(f"{database}: {', '.join(names) or 'nothing to do'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
