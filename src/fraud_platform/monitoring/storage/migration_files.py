"""The numbered SQL files of a database."""

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

NAME = re.compile(r"(\d{4})_[a-z0-9_]+\.sql")
# A comment or a semicolon inside of quotes is only text.
QUOTED_COMMENT_OR_END = re.compile(
    r"""('(?:\\.|[^'\\])*'|"[^"]*"|`[^`]*`)|--[^\n]*|/\*.*?\*/|(;)""", re.DOTALL
)
# The body of a function, where END closes a block and not the transaction.
BODY = re.compile(r"\$(\w*)\$.*?\$\1\$", re.DOTALL)
# It would end the transaction of the migration before its record is written.
ENDS_TRANSACTION = re.compile(
    r"(?:COMMIT|ROLLBACK|ABORT|END|PREPARE\s+TRANSACTION)\b", re.IGNORECASE
)
# ClickHouse has no transaction for a file. After a kill every statement runs again, so each one
# has to change nothing the second time.
REPEATABLE = re.compile(
    r"CREATE (?:DATABASE|TABLE|VIEW|MATERIALIZED VIEW) IF NOT EXISTS\s"
    r"|DROP (?:TABLE|VIEW) IF EXISTS\s"
    r"|ALTER TABLE \S+\s+ADD (?:COLUMN|INDEX|PROJECTION|CONSTRAINT) IF NOT EXISTS\s"
    r"|ALTER TABLE \S+\s+DROP (?:COLUMN|INDEX|PROJECTION|CONSTRAINT) IF EXISTS\s"
)
# Only the first action of an ALTER is checked above, so it can have no other.
SECOND_ACTION = re.compile(r"ALTER\b.*,\s*(?:[A-Z]+ )+", re.DOTALL)
# A kill leaves the table with a part of its rows, and the next run would not fill the rest.
FILLS_WHILE_CREATING = re.compile(
    r"CREATE TABLE\b.*\bAS\s+(?:SELECT|WITH)\b|\bPOPULATE\b", re.DOTALL
)


class MigrationError(Exception):
    """The migrations cannot be applied."""


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    text: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.text.encode()).hexdigest()

    def statements(self) -> list[str]:
        """The parts of the file that end with a semicolon, without the comments."""

        def clean(match: re.Match[str]) -> str:
            return match[1] or ("\0" if match[2] else " ")

        parts = QUOTED_COMMENT_OR_END.sub(clean, self.text).split("\0")
        return [part.strip() for part in parts if part.strip()]


@dataclass(frozen=True)
class Applied:
    """What a database says about one file."""

    version: int
    name: str
    checksum: str
    finished: bool = True


def read_migrations(folder: Path) -> list[Migration]:
    found = []
    for path in sorted(folder.glob("*.sql")):
        match = NAME.fullmatch(path.name)
        if match is None:
            raise MigrationError(f"{path.name} is not a name like 0001_first_tables.sql")
        found.append(Migration(int(match[1]), path.stem, path.read_text(encoding="utf-8")))
    if not found:
        raise MigrationError(f"There are no migrations in {folder}")
    if [one.version for one in found] != list(range(1, len(found) + 1)):
        raise MigrationError(f"The numbers in {folder} do not go one by one from 0001")
    return found


def check_transaction(migrations: Iterable[Migration]) -> None:
    for one in migrations:
        outside = Migration(one.version, one.name, BODY.sub("''", one.text))
        if any(ENDS_TRANSACTION.match(statement) for statement in outside.statements()):
            raise MigrationError(f"{one.name} ends its own transaction")


def check_repeatable(migrations: Iterable[Migration]) -> None:
    for one in migrations:
        for number, statement in enumerate(one.statements(), start=1):
            if (
                not REPEATABLE.match(statement)
                or SECOND_ACTION.match(statement)
                or FILLS_WHILE_CREATING.search(statement)
            ):
                raise MigrationError(f"Statement {number} of {one.name} cannot run twice")


def pending(migrations: list[Migration], applied: Iterable[Applied]) -> list[Migration]:
    """What is left to do, after checking that nothing already done has changed."""
    files = {one.version: one for one in migrations}
    finished = set()
    for record in applied:
        file = files.get(record.version)
        if file is None:
            raise MigrationError(f"The database has {record.name}, which is not in this folder")
        if (file.name, file.checksum) != (record.name, record.checksum):
            raise MigrationError(f"{record.name} changed after it was applied. Add a new file")
        if record.finished:
            finished.add(record.version)
    left = [one for one in migrations if one.version not in finished]
    if left and finished and max(finished) > left[0].version:
        raise MigrationError(f"{left[0].name} was not applied before the ones after it")
    return left
