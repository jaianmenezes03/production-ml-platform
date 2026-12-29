"""Back up the PostgreSQL of the monitoring services to a file, and restore it."""

import argparse
import hashlib
import os
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).parents[1]
FOLDER = ROOT / "backups"
COMPOSE = ("docker", "compose")
DATABASE = "--dbname=monitoring"
SECONDS = 1800
# `poe monitoring` leaves the database with an extension and nothing else.
OBJECTS = """
SELECT (SELECT count(*) FROM pg_namespace
        WHERE nspname !~ '^pg_' AND nspname NOT IN ('information_schema', 'public'))
     + (SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace)
     + (SELECT count(*) FROM pg_largeobject_metadata)
     + (SELECT count(*) FROM pg_proc p WHERE pronamespace = 'public'::regnamespace AND NOT EXISTS
        (SELECT FROM pg_depend d WHERE d.objid = p.oid AND d.classid = 'pg_proc'::regclass
         AND d.deptype = 'e'))
"""


class BackupError(Exception):
    """The backup was not made, or not restored."""


def postgres(compose: Sequence[str], *command: str, source: Path | None = None) -> str:
    """Run a program of the container as the administrator, who enters only from inside it."""
    arguments = [*compose, "exec", "-T", "postgres", *command]
    with (source or Path(os.devnull)).open("rb") as content:
        result = subprocess.run(
            arguments, cwd=ROOT, stdin=content, capture_output=True, timeout=SECONDS, check=False
        )
    if result.returncode:
        raise BackupError(f"{command[0]} failed. {result.stderr.decode(errors='replace').strip()}")
    return result.stdout.decode()


def checksum(path: Path) -> str:
    with path.open("rb") as content:
        return hashlib.file_digest(content, "sha256").hexdigest()


def checksum_file(path: Path) -> Path:
    return path.with_name(f"{path.name}.sha256")


def back_up(compose: Sequence[str] = COMPOSE, folder: Path = FOLDER) -> Path:
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / f"monitoring-{datetime.now(UTC):%Y%m%dT%H%M%S%f}Z.dump"
    # A file with the final name is always complete.
    partial = path.with_name(f"{path.name}.partial")
    dump = ["pg_dump", "--format=custom", "--lock-wait-timeout=60s", DATABASE]
    try:
        partial.touch(mode=0o600, exist_ok=False)
        with partial.open("wb") as output:
            result = subprocess.run(
                [*compose, "exec", "-T", "postgres", *dump],
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.PIPE,
                timeout=SECONDS,
                check=False,
            )
        if result.returncode:
            raise BackupError(f"pg_dump failed. {result.stderr.decode(errors='replace').strip()}")
        # It reads the file to the end, so an output that was cut on the way is noticed now.
        postgres(compose, "pg_restore", "--file=/dev/null", source=partial)
        checksum_file(path).write_text(f"{checksum(partial)}\n", encoding="utf-8")
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    return path


def restore(path: Path, compose: Sequence[str] = COMPOSE) -> None:
    expected = checksum_file(path)
    if not path.is_file() or not expected.is_file():
        raise BackupError(f"{path} and its file .sha256 have to be there")
    if checksum(path) != expected.read_text(encoding="utf-8").strip():
        raise BackupError(f"{path} is not the file that was written. It was cut or changed")
    query = ["psql", "-qAtX", "-v", "ON_ERROR_STOP=1", DATABASE, "-c", OBJECTS]
    if postgres(compose, *query).strip() != "0":
        raise BackupError("The database is not empty, so nothing was restored")
    # All of it or nothing.
    command = ["pg_restore", "--single-transaction", "--exit-on-error", DATABASE]
    postgres(compose, *command, source=path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("backup", help="write the whole database to the folder backups")
    commands.add_parser("restore", help="only into an empty database").add_argument(
        "file", type=Path
    )
    arguments = parser.parse_args()
    try:
        if arguments.command == "backup":
            sys.stdout.write(f"{back_up()}\n")
        else:
            restore(arguments.file)
            sys.stdout.write(f"Restored {arguments.file}\n")
    except (BackupError, OSError, subprocess.TimeoutExpired) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
