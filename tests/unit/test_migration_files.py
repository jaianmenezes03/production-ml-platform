"""The rules of the migration files. The databases are in `tests/stack/test_migrations.py`."""

import hashlib
import json
import socket
import sys
from pathlib import Path

import pytest

from fraud_platform.monitoring.storage import migrate
from fraud_platform.monitoring.storage.migration_files import (
    Applied,
    Migration,
    MigrationError,
    check_repeatable,
    check_transaction,
    pending,
    read_migrations,
)

ROOT = Path(__file__).parents[2]
FIRST = Migration(1, "0001_first", "SELECT 1;\n")
SECOND = Migration(2, "0002_second", "SELECT 2;\n")
THIRD = Migration(3, "0003_third", "SELECT 3;\n")


def done(migration: Migration, *, finished: bool = True) -> Applied:
    checksum = hashlib.sha256(migration.text.encode()).hexdigest()
    return Applied(migration.version, migration.name, checksum, finished)


def test_the_files_of_the_repository_follow_the_rules() -> None:
    check_transaction(read_migrations(ROOT / "migrations" / "postgres"))
    check_repeatable(read_migrations(ROOT / "migrations" / "clickhouse"))


def test_files_are_read_in_order(tmp_path: Path) -> None:
    for name in ("0002_second", "0001_first"):
        (tmp_path / f"{name}.sql").write_text(f"SELECT '{name}';", encoding="utf-8")
    found = read_migrations(tmp_path)
    assert [(one.version, one.name) for one in found] == [(1, "0001_first"), (2, "0002_second")]
    assert found[0].checksum == hashlib.sha256(b"SELECT '0001_first';").hexdigest()


@pytest.mark.parametrize(
    ("names", "message"),
    [
        ([], "no migrations"),
        (["0002_second"], "one by one"),
        (["0001_first", "0003_third"], "one by one"),
        (["0001_first", "0001_other"], "one by one"),
        (["1_first"], "not a name"),
        (["0001_First"], "not a name"),
    ],
)
def test_a_folder_with_a_hole_or_a_wrong_name_is_refused(
    tmp_path: Path, names: list[str], message: str
) -> None:
    for name in names:
        (tmp_path / f"{name}.sql").write_text("SELECT 1;", encoding="utf-8")
    with pytest.raises(MigrationError, match=message):
        read_migrations(tmp_path)


def test_a_statement_ends_with_a_semicolon_outside_of_quotes_and_comments() -> None:
    quoted = "'x;\n-- kept;\n it''s \\' /* kept */'"
    text = f"-- a comment;\nCREATE a {quoted}; /* b;\n */ CREATE `b;`;\n-- the end\n"
    assert Migration(1, "0001_a", text).statements() == [f"CREATE a {quoted}", "CREATE `b;`"]


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE TABLE events.a (id Int64)",
        "CREATE OR REPLACE VIEW events.a AS SELECT 1",
        "INSERT INTO events.a VALUES (1)",
        "DROP TABLE events.a",
        "ALTER TABLE events.a ADD COLUMN b Int64",
        "ALTER TABLE events.a DELETE WHERE 1",
        "ALTER TABLE events.a ADD COLUMN IF NOT EXISTS b Int64, ADD COLUMN c Int64",
        "CREATE TABLE IF NOT EXISTS events.a ENGINE = MergeTree ORDER BY id\nAS SELECT 1 AS id",
        "CREATE MATERIALIZED VIEW IF NOT EXISTS events.a ENGINE = Log POPULATE AS SELECT 1",
    ],
)
def test_a_statement_that_cannot_run_twice_is_refused(statement: str) -> None:
    good = "CREATE DATABASE IF NOT EXISTS events;\n"
    with pytest.raises(MigrationError, match="Statement 2 of 0001_a"):
        check_repeatable([Migration(1, "0001_a", f"{good}{statement};\n")])


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER TABLE events.a ADD COLUMN IF NOT EXISTS b Decimal(9, 2)",
        "CREATE MATERIALIZED VIEW IF NOT EXISTS events.a TO events.b AS SELECT 1",
        "ALTER TABLE events.a ADD COLUMN IF NOT EXISTS b Int64",
        "ALTER TABLE events.a\n    DROP INDEX IF EXISTS b",
        "DROP VIEW IF EXISTS events.a",
    ],
)
def test_a_statement_that_can_run_twice_is_accepted(statement: str) -> None:
    check_repeatable([Migration(1, "0001_a", f"{statement};\n")])


def test_the_end_of_a_block_does_not_end_the_transaction() -> None:
    body = "CREATE FUNCTION a() RETURNS void AS $x$\nBEGIN\n  BEGIN\n  END;\nEND;\n$x$;"
    check_transaction([Migration(1, "0001_a", f"{body}\n-- COMMIT;\n")])


@pytest.mark.parametrize(
    "statement", ["COMMIT;", "  rollback;", "COMMIT AND CHAIN;", "END;", "SELECT 2; Abort;"]
)
def test_a_file_that_ends_its_transaction_is_refused(statement: str) -> None:
    with pytest.raises(MigrationError, match="0001_a ends its own transaction"):
        check_transaction([Migration(1, "0001_a", f"SELECT 1;\n{statement}\n")])


def test_only_what_is_missing_is_left() -> None:
    every = [FIRST, SECOND, THIRD]
    assert pending(every, []) == every
    assert pending(every, [done(FIRST)]) == [SECOND, THIRD]
    assert pending(every, [done(FIRST), done(SECOND, finished=False)]) == [SECOND, THIRD]
    assert pending(every, [done(one) for one in every]) == []


@pytest.mark.parametrize(
    ("applied", "message"),
    [
        ([Applied(1, FIRST.name, "other")], "0001_first changed"),
        ([Applied(1, FIRST.name, "other", finished=False)], "0001_first changed"),
        ([Applied(1, "0001_other", FIRST.checksum)], "0001_other changed"),
        ([done(FIRST), done(THIRD)], "0003_third, which is not in this folder"),
        ([done(SECOND)], "0001_first was not applied before"),
    ],
)
def test_a_history_that_does_not_match_is_refused(applied: list[Applied], message: str) -> None:
    with pytest.raises(MigrationError, match=message):
        pending([FIRST, SECOND], applied)


def test_a_database_that_does_not_answer_is_an_error_without_the_password(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    passwords = {store: {"migrations": f"hidden-{store}"} for store in ("postgres", "clickhouse")}
    path = tmp_path / "passwords.json"
    path.write_text(json.dumps(passwords), encoding="utf-8")
    with socket.socket() as closed:
        # The port is taken and nothing listens on it.
        closed.bind(("127.0.0.1", 0))
        port = str(closed.getsockname()[1])
        options = ["--folder", str(ROOT / "migrations"), "--passwords", str(path)]
        ports = ["--postgres-port", port, "--clickhouse-port", port]
        monkeypatch.setattr(sys, "argv", ["migrate", *options, *ports])
        assert migrate.main() == 1
    output = capsys.readouterr()
    assert output.err.strip()
    assert "hidden" not in output.err + output.out
    assert "hidden" not in repr(migrate.Stores(1, 2, "hidden", "hidden"))
