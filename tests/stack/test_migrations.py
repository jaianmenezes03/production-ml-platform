"""The migrations and the backup, on a private copy of the services of `monitoring`."""

import hashlib
import json
import shutil
import subprocess
import sys
import threading
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest
from monitoring_copy import ROOT, ask_clickhouse, ask_postgres, private_copy, succeeded

import monitoring_stack
import postgres_backup
from fraud_platform.events.content import Message, write
from fraud_platform.events.labels import LabelEvent
from fraud_platform.events.predictions import ModelInputs, PredictionEvent
from fraud_platform.events.transactions import Delivery, TransactionEvent, encode

pytestmark = pytest.mark.monitoring

MIGRATIONS = ROOT / "migrations"
DATABASES = ("events", "aggregates", "evaluation")
KILLED = 9
OURS = "('events', 'aggregates', 'evaluation', 'default')"
TABLES = (
    "SELECT database, name, create_table_query FROM system.tables WHERE database IN {} "
    "ORDER BY database, name"
)
NAMES = "SELECT name FROM system.databases WHERE name IN {} ORDER BY name"
INSERT_ONE = "INSERT INTO {}.check VALUES (1)"
READ_ONE = "SELECT id FROM {}.check"
READ_EVENT = (
    "SELECT * EXCEPT (arrived_at) FROM events.{} FORMAT JSONEachRow "
    "SETTINGS output_format_json_quote_64bit_integers = 0"
)
JUST_ARRIVED = "SELECT count() FROM events.{} WHERE abs(now() - arrived_at) < 600"
# It dies right after the given number of calls to the databases, without closing anything.
KILL = f"""
import os, sys
import httpx, psycopg
from fraud_platform.monitoring.storage import migrate

left = int(sys.argv.pop(1))

def counted(function):
    def call(*arguments, **options):
        global left
        if left == 0:
            os._exit({KILLED})
        left -= 1
        return function(*arguments, **options)
    return call

psycopg.Connection.execute = counted(psycopg.Connection.execute)
httpx.Client.post = counted(httpx.Client.post)
raise SystemExit(migrate.main())
"""
MODULE = ("-m", "fraud_platform.monitoring.storage.migrate")
SIMULATED = datetime(2021, 3, 4, 5, 6, 7, 123456)
REAL = datetime(2026, 12, 29, 10, 11, 12, 654321, tzinfo=UTC)


@dataclass(frozen=True)
class Copy:
    compose: tuple[str, ...]
    folder: Path

    @property
    def passwords(self) -> monitoring_stack.Passwords:
        return monitoring_stack.read_passwords(self.folder)

    def port(self, service: str, port: int) -> str:
        return succeeded(*self.compose, "port", service, str(port)).rsplit(":", 1)[1]

    def command(self, *program: str, folder: Path = MIGRATIONS) -> list[str]:
        return [
            *(sys.executable, *(program or MODULE)),
            *("--folder", str(folder), "--passwords", str(self.folder / "passwords.json")),
            *("--postgres-port", self.port("postgres", 5432)),
            *("--clickhouse-port", self.port("clickhouse", 8123)),
        ]

    def migrate(self, *program: str, folder: Path = MIGRATIONS) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.command(*program, folder=folder),
            capture_output=True,
            encoding="utf-8",
            timeout=200,
            check=False,
        )

    def clickhouse(self, query: str, user: str = "migrations", body: bytes = b"") -> str:
        address = f"http://127.0.0.1:{self.port('clickhouse', 8123)}"
        password = self.passwords["clickhouse"][user]
        answer = ask_clickhouse(user, password, query, body, address)
        assert answer.status_code == 200, answer.text
        return answer.text.strip()

    def refused_by_clickhouse(self, user: str, query: str) -> bool:
        address = f"http://127.0.0.1:{self.port('clickhouse', 8123)}"
        answer = ask_clickhouse(user, self.passwords["clickhouse"][user], query, address=address)
        return "ACCESS_DENIED" in answer.text

    def postgres(self, user: str, query: str) -> subprocess.CompletedProcess[str]:
        return ask_postgres(user, self.passwords["postgres"][user], query, compose=self.compose)

    def value(self, query: str, user: str = "migrations") -> str:
        result = self.postgres(user, query)
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    def connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(
            host="127.0.0.1",
            port=int(self.port("postgres", 5432)),
            user="migrations",
            password=self.passwords["postgres"]["migrations"],
            dbname="monitoring",
            connect_timeout=10,
        )

    def schema(self) -> dict[str, list[str]]:
        """Everything that the migrations make, with the rights and what each file left written."""
        dump = succeeded(
            *(*self.compose, "exec", "-T", "postgres"),
            *("pg_dump", "--schema-only", "--dbname=monitoring"),
        )
        return {
            # These two lines have a random key.
            "postgres": [
                line
                for line in dump.splitlines()
                if not line.startswith(("\\restrict", "\\unrestrict"))
            ],
            "postgres history": self.value(
                "SELECT version, name, checksum FROM public.migrations ORDER BY version"
            ).splitlines(),
            "clickhouse": self.clickhouse(TABLES.format(OURS)).splitlines(),
            "databases": self.clickhouse(NAMES.format(OURS)).splitlines(),
            "clickhouse history": self.clickhouse(
                "SELECT DISTINCT version, name, checksum FROM default.migrations "
                "WHERE finished ORDER BY version"
            ).splitlines(),
        }

    def reset(self) -> None:
        """Leave both databases as `poe monitoring` does. Only for this copy."""
        psql = ("exec", "-T", "postgres", "psql", "-qX", "-v", "ON_ERROR_STOP=1", "-o", "/dev/null")
        succeeded(
            *(*self.compose, *psql),
            text="DROP DATABASE monitoring WITH (FORCE);\n"
            + monitoring_stack.roles_script(self.passwords["postgres"]),
        )
        for name in DATABASES:
            self.clickhouse(f"DROP DATABASE IF EXISTS {name} SYNC")
        self.clickhouse("DROP TABLE IF EXISTS default.migrations SYNC")


@pytest.fixture(scope="module")
def shared_copy(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Copy]:
    folder = tmp_path_factory.mktemp("migrations")
    with private_copy(folder) as compose:
        yield Copy(compose, folder)


@pytest.fixture
def empty(shared_copy: Copy) -> Copy:
    shared_copy.reset()
    return shared_copy


@pytest.fixture
def migrated(empty: Copy) -> Copy:
    done = empty.migrate()
    assert done.returncode == 0, done.stderr
    return empty


def test_every_start_ends_with_the_same_schema(empty: Copy, tmp_path: Path) -> None:
    done = empty.migrate()
    assert done.returncode == 0, done.stderr
    expected = empty.schema()
    files = {name: sorted((MIGRATIONS / name).iterdir()) for name in ("postgres", "clickhouse")}
    for store, paths in files.items():
        assert len(expected[f"{store} history"]) == len(paths)
    assert expected["databases"] == sorted((*DATABASES, "default"))

    again = empty.migrate()
    assert again.stdout.splitlines() == ["PostgreSQL: nothing to do", "ClickHouse: nothing to do"]
    assert empty.schema() == expected

    # The previous version is the folder without the last file of each database.
    empty.reset()
    previous = tmp_path / "previous"
    shutil.copytree(MIGRATIONS, previous)
    for store, paths in files.items():
        (previous / store / paths[-1].name).unlink()
    assert empty.migrate(folder=previous).returncode == 0
    assert empty.schema() != expected
    after = empty.migrate()
    assert after.stdout.splitlines() == [
        f"PostgreSQL: {files['postgres'][-1].stem}",
        f"ClickHouse: {files['clickhouse'][-1].stem}",
    ]
    assert empty.schema() == expected
    # An older version of the code never works on a newer database.
    older = empty.migrate(folder=previous)
    assert older.returncode == 1
    assert "is not in this folder" in older.stderr
    assert empty.schema() == expected


def test_two_at_once_do_not_collide(migrated: Copy) -> None:
    expected = migrated.schema()
    migrated.reset()
    processes = [
        subprocess.Popen(
            migrated.command(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8"
        )
        for _ in range(3)
    ]
    results = [process.communicate(timeout=200) for process in processes]
    assert [process.returncode for process in processes] == [0, 0, 0], results
    # One of them did everything, and the others waited and found it done.
    nothing = "PostgreSQL: nothing to do\nClickHouse: nothing to do\n"
    assert [output for output, _ in results].count(nothing) == 2
    assert migrated.schema() == expected
    twice = "SELECT max(n) FROM (SELECT count() AS n FROM default.migrations GROUP BY version)"
    assert migrated.clickhouse(twice) == "2"


def test_an_edited_file_is_refused(migrated: Copy, tmp_path: Path) -> None:
    expected = migrated.schema()
    for path in sorted(MIGRATIONS.glob("*/*.sql")):
        edited = tmp_path / path.stem
        shutil.copytree(MIGRATIONS, edited)
        with (edited / path.relative_to(MIGRATIONS)).open("a", encoding="utf-8") as file:
            file.write("-- one more line\n")
        refused = migrated.migrate(folder=edited)
        assert refused.returncode == 1
        assert f"{path.stem} changed after it was applied" in refused.stderr
    assert migrated.schema() == expected


def test_a_file_edited_after_a_kill_is_refused(empty: Copy, tmp_path: Path) -> None:
    folder = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS, folder)
    file = folder / "clickhouse" / "0003_broken.sql"
    good = "CREATE TABLE IF NOT EXISTS aggregates.half (id Int64) ENGINE = MergeTree ORDER BY id;\n"
    file.write_text(good + "CREATE TABLE IF NOT EXISTS aggregates.bad (id Wrong);\n", "utf-8")
    assert "Wrong" in empty.migrate(folder=folder).stderr
    # The first half is there, so the text of the file cannot change any more.
    assert empty.clickhouse("EXISTS TABLE aggregates.half") == "1"
    file.write_text(good, encoding="utf-8")
    refused = empty.migrate(folder=folder)
    assert refused.returncode == 1
    assert "0003_broken changed after it was applied" in refused.stderr


def test_a_failure_in_postgres_leaves_nothing_of_its_file(empty: Copy, tmp_path: Path) -> None:
    folder = tmp_path / "migrations"
    shutil.copytree(MIGRATIONS, folder)
    file = folder / "postgres" / "0003_broken.sql"
    file.write_text("CREATE TABLE state.half ();\nSELECT 1 / 0;\n", encoding="utf-8")
    assert "division by zero" in empty.migrate(folder=folder).stderr
    assert empty.value("SELECT to_regclass('state.half') IS NULL") == "t"
    assert empty.value("SELECT max(version) FROM public.migrations") == "2"


def test_killed_after_each_step_it_can_run_again(migrated: Copy) -> None:
    expected = migrated.schema()
    steps = 0
    while True:
        migrated.reset()
        killed = migrated.migrate("-c", KILL, str(steps))
        if killed.returncode == 0:
            break
        assert killed.returncode == KILLED, killed.stderr
        done = migrated.migrate()
        assert done.returncode == 0, done.stderr
        assert migrated.schema() == expected, f"after step {steps}"
        steps += 1
    # The lock, the two histories, both reads, two calls for each file and more for ClickHouse.
    assert steps == 5 + 2 * 4 + 6


def test_each_user_of_clickhouse_is_refused_what_it_should_not_do(migrated: Copy) -> None:
    for name in ("aggregates", "evaluation"):
        migrated.clickhouse(f"CREATE TABLE {name}.check (id Int64) ENGINE = MergeTree ORDER BY id")
    label = "INSERT INTO events.labels (transaction_id, revision) VALUES ('a', 1)"
    for name in ("aggregates", "evaluation"):
        migrated.clickhouse(INSERT_ONE.format(name), "monitoring")
        assert migrated.clickhouse(READ_ONE.format(name), "monitoring") == "1"
        for query in (INSERT_ONE.format(name), READ_ONE.format(name)):
            assert migrated.refused_by_clickhouse("ingestion", query), query
    migrated.clickhouse(label, "ingestion")
    assert migrated.clickhouse("SELECT count() FROM events.labels", "monitoring") == "1"
    assert migrated.refused_by_clickhouse("monitoring", label)
    assert migrated.refused_by_clickhouse("ingestion", "SELECT card_id FROM events.predictions")
    for user in ("ingestion", "monitoring"):
        for query in (
            "ALTER TABLE events.labels DELETE WHERE 1",
            "TRUNCATE TABLE events.labels",
            "DROP TABLE evaluation.check",
            "ALTER TABLE evaluation.check DELETE WHERE 1",
            "CREATE TABLE aggregates.other (id Int64) ENGINE = MergeTree ORDER BY id",
            "SELECT name FROM default.migrations",
            "INSERT INTO default.migrations (version) VALUES (9)",
        ):
            assert migrated.refused_by_clickhouse(user, query), (user, query)


def test_each_user_of_postgres_is_refused_what_it_should_not_do(migrated: Copy) -> None:
    alert = "INSERT INTO state.alerts (key, severity, evidence) VALUES ('a', 'warning', '{}')"
    request = (
        "INSERT INTO state.retraining_requests (key, reason, evidence) "
        "VALUES ('{}', 'asked_by_a_person', '{{}}')"
    )
    approval = (
        "INSERT INTO state.approvals (request_id, decision, note) VALUES (1, 'approved', 'a')"
    )
    audit = "INSERT INTO audit.entries (action, subject) VALUES ('asked', 'request 1')"
    allowed = {
        "monitoring": (alert, "UPDATE state.alerts SET closed_at = now()", request.format("a")),
        "approver": (request.format("b"), approval),
    }
    for user, queries in allowed.items():
        for query in (*queries, audit, "SELECT * FROM state.approvals, audit.entries"):
            migrated.value(query, user)
    written = "SELECT string_agg({}, ',' ORDER BY {}) FROM {}"
    assert (
        migrated.value(written.format("requested_by", "request_id", "state.retraining_requests"))
        == "monitoring,approver"
    )
    assert migrated.value("SELECT decided_by FROM state.approvals") == "approver"
    assert (
        migrated.value(written.format("actor", "entry_id", "audit.entries"))
        == "monitoring,approver"
    )

    both = (
        "UPDATE audit.entries SET action = 'x'",
        "DELETE FROM audit.entries",
        "TRUNCATE audit.entries",
        "INSERT INTO audit.entries (action, subject, actor) VALUES ('a', 'b', 'someone')",
        "INSERT INTO audit.entries (action, subject, recorded_at) VALUES ('a', 'b', now())",
        "ALTER TABLE audit.entries DISABLE TRIGGER ALL",
        "DELETE FROM state.alerts",
        "UPDATE state.alerts SET severity = 'critical'",
        "UPDATE state.approvals SET decision = 'refused'",
        "UPDATE state.retraining_requests SET reason = 'confirmed_loss'",
        "SELECT * FROM public.migrations",
        "CREATE TABLE state.other ()",
    )
    refused = {
        "monitoring": (*both, approval),
        "approver": (
            *both,
            alert,
            "UPDATE state.alerts SET closed_at = now()",
            "INSERT INTO state.approvals (request_id, decision, note, decided_by) "
            "VALUES (2, 'approved', 'a', 'someone')",
        ),
    }
    for user, queries in refused.items():
        for query in queries:
            error = migrated.postgres(user, query).stderr
            assert "permission denied" in error or "must be owner" in error, (user, query, error)
    second = migrated.postgres("approver", approval)
    assert "duplicate key" in second.stderr


def test_the_audit_refuses_a_change_also_from_its_owner(migrated: Copy) -> None:
    migrated.value("INSERT INTO audit.entries (action, subject) VALUES ('a', 'b')")
    check_the_audit(migrated)


def check_the_audit(copy: Copy) -> None:
    before = copy.value("SELECT count(*) FROM audit.entries WHERE action = 'a'")
    assert int(before) > 0
    for query in (
        "UPDATE audit.entries SET action = 'x'",
        "DELETE FROM audit.entries",
        "TRUNCATE audit.entries",
    ):
        assert "The audit only accepts new rows" in copy.postgres("migrations", query).stderr
    assert copy.value("SELECT count(*) FROM audit.entries WHERE action = 'a'") == before


def events() -> dict[str, tuple[bytes, Message]]:
    """One event for each table, with a value of its own in every field and both kinds of null."""
    inputs: dict[str, Any] = {
        name: number + 0.1 for number, name in enumerate(ModelInputs.model_fields, start=1)
    }
    whole = [name for name in inputs if "count" in name]
    inputs |= {name: number for number, name in enumerate(whole, start=101)}
    inputs |= {"category": "travel", "hour_of_day": 23, "card_amount_mean_30d": None}
    prediction = PredictionEvent(
        version=1,
        request_id=uuid.uuid4().hex,
        occurred_at=SIMULATED,
        sent_at=REAL,
        producer="fraud-api",
        process_id=uuid.uuid4().hex,
        sequence=2**63 - 1,
        transaction_id="a:1",
        card_id=2**63 - 2,
        score=0.1 + 0.2,
        decision="review",
        review_threshold=0.25,
        decline_threshold=None,
        model_name="fraud-model",
        model_version=1,
        model_digest=hashlib.sha256(b"model").hexdigest(),
        latest_known_transaction=None,
        features=ModelInputs(**inputs),
    )
    label = LabelEvent(
        version=1,
        transaction_id="a:1",
        revision=2**31 - 1,
        occurred_at=SIMULATED,
        known_at=SIMULATED.replace(year=2022),
        sent_at=REAL,
        producer="replay",
        status="withdrawn",
    )
    transaction = TransactionEvent(
        "a:1", 7, SIMULATED, 12.34, "travel", 1.5, -2.5, 3.5, -4.5, Delivery(REAL, "replay")
    )
    return {
        "transactions": (encode(transaction), transaction.message()),
        "predictions": (write(prediction), prediction),
        "labels": (write(label), label),
    }


def same_form(value: object) -> object:
    """The text of a time or an id in ClickHouse, in the form of an event."""
    if isinstance(value, dict):
        return {name: same_form(one) for name, one in value.items()}
    if isinstance(value, str) and len(value) == 36 and value.count("-") == 4:
        return uuid.UUID(value).hex
    if isinstance(value, str) and len(value) == 26 and value[10] == " ":
        return value.replace(" ", "T")
    return value


def test_the_tables_keep_every_field_of_an_event(migrated: Copy) -> None:
    strict = "SETTINGS date_time_input_format = 'best_effort', input_format_skip_unknown_fields = 0"
    for table, (content, message) in events().items():
        insert = f"INSERT INTO events.{table} {strict}, insert_deduplication_token = 'one' "
        for _ in range(2):
            migrated.clickhouse(insert + "FORMAT JSONEachRow", "ingestion", content)
        # The same batch, sent again, has the same token and adds nothing.
        (row,) = migrated.clickhouse(READ_EVENT.format(table), "monitoring").splitlines()
        found = same_form(json.loads(row))
        expected = json.loads(content)
        expected["sent_at"] = expected["sent_at"].removesuffix("+00:00")
        assert found == expected
        assert set(expected) == set(type(message).model_fields)

        assert migrated.clickhouse(JUST_ARRIVED.format(table), "monitoring") == "1"

    old, _ = events()["transactions"]
    first = {
        name: value
        for name, value in json.loads(old).items()
        if name not in ("version", "sent_at", "producer")
    }
    migrated.clickhouse(
        f"INSERT INTO events.transactions {strict} FORMAT JSONEachRow",
        "ingestion",
        json.dumps(first | {"trans_num": "old"}).encode(),
    )
    nulls = "SELECT count() FROM events.transactions WHERE version IS NULL AND producer IS NULL"
    assert migrated.clickhouse(nulls, "monitoring") == "1"


def test_a_backup_made_during_writes_is_restored_in_an_empty_server(
    migrated: Copy, tmp_path: Path
) -> None:
    # Enough rows for the writes to go on during the copy.
    migrated.value(
        "INSERT INTO audit.entries (action, subject) "
        "SELECT 'old', md5(n::text) FROM generate_series(1, 200000) n"
    )
    stop, started = threading.Event(), threading.Event()

    def write_rows() -> None:
        with migrated.connect() as connection:
            number = 0
            while not stop.is_set():
                number += 1
                with connection.transaction():
                    connection.execute(
                        "INSERT INTO audit.entries (action, subject) VALUES ('a', %s)", [number]
                    )
                    connection.execute(
                        "INSERT INTO state.alerts (key, severity, evidence) "
                        "VALUES (%s, 'warning', '{}')",
                        [number],
                    )
                    connection.execute(
                        "INSERT INTO state.retraining_requests (key, reason, evidence) "
                        "VALUES (%s, 'asked_by_a_person', '{}')",
                        [number],
                    )
                    connection.execute(
                        "INSERT INTO state.approvals (request_id, decision, note) "
                        "SELECT max(request_id), 'approved', 'a' FROM state.retraining_requests"
                    )
                if number == 10:
                    started.set()

    writer = threading.Thread(target=write_rows)
    writer.start()
    try:
        assert started.wait(30)
        backup = postgres_backup.back_up(migrated.compose, tmp_path / "backups")
    finally:
        stop.set()
        writer.join(30)
    assert not writer.is_alive()
    rows = (
        "SELECT (SELECT count(*) FROM audit.entries WHERE action = 'a'),"
        "(SELECT count(*) FROM state.alerts), (SELECT count(*) FROM state.retraining_requests),"
        "(SELECT count(*) FROM state.approvals)"
    )
    schema = migrated.schema()
    assert {path.name for path in backup.parent.iterdir()} == {
        backup.name,
        f"{backup.name}.sha256",
    }

    folder = tmp_path / "other"
    folder.mkdir()
    with private_copy(folder) as compose:
        other = Copy(compose, folder)
        nothing = other.value(postgres_backup.OBJECTS)
        assert nothing == "0"
        check_a_cut_file(other, backup, tmp_path)

        postgres_backup.restore(backup, compose)
        counts = {int(count) for count in other.value(rows).split("|")}
        assert len(counts) == 1
        saved = counts.pop()
        assert 10 <= saved < int(migrated.value(rows).split("|")[0])
        assert other.value("SELECT count(*) FROM audit.entries WHERE action = 'old'") == "200000"

        assert other.migrate().stdout.startswith("PostgreSQL: nothing to do\n")
        assert other.schema() == schema
        check_the_audit(other)
        # The numbers go on after the ones that were restored.
        other.value("INSERT INTO audit.entries (action, subject) VALUES ('new', 'b')", "monitoring")

        before = other.value(rows)
        with pytest.raises(postgres_backup.BackupError, match="not empty"):
            postgres_backup.restore(backup, compose)
        assert other.value(rows) == before


def check_a_cut_file(empty_server: Copy, backup: Path, folder: Path) -> None:
    content = backup.read_bytes()
    cut = folder / "cut.dump"
    for part in (0.5, 0.95):
        cut.write_bytes(content[: int(len(content) * part)])
        checksum = postgres_backup.checksum_file(cut)
        shutil.copy(postgres_backup.checksum_file(backup), checksum)
        with pytest.raises(postgres_backup.BackupError, match="cut or changed"):
            postgres_backup.restore(cut, empty_server.compose)
        # Also when the checksum is the one of the cut file, so that only PostgreSQL notices.
        checksum.write_text(hashlib.sha256(cut.read_bytes()).hexdigest(), encoding="utf-8")
        with pytest.raises(postgres_backup.BackupError, match="pg_restore failed"):
            postgres_backup.restore(cut, empty_server.compose)
        assert empty_server.value(postgres_backup.OBJECTS) == "0"


@pytest.mark.parametrize(
    ("create", "count"),
    [
        ("CREATE TABLE public.kept AS SELECT 1 AS id", "SELECT count(*) FROM public.kept"),
        ("SELECT lo_create(0)", "SELECT count(*) FROM pg_largeobject_metadata"),
        (
            "CREATE FUNCTION public.kept() RETURNS int LANGUAGE sql AS 'SELECT 1'",
            "SELECT public.kept()",
        ),
    ],
)
def test_one_object_is_enough_to_refuse_a_restore(
    empty: Copy, tmp_path: Path, create: str, count: str
) -> None:
    backup = postgres_backup.back_up(empty.compose, tmp_path)
    empty.value(create)
    with pytest.raises(postgres_backup.BackupError, match="not empty"):
        postgres_backup.restore(backup, empty.compose)
    assert empty.value(count) == "1"
