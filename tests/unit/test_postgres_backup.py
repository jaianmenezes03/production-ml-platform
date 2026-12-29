"""The backup when a program fails. The real one is in `tests/stack/test_migrations.py`."""

import hashlib
import subprocess
from pathlib import Path
from typing import IO

import pytest

import postgres_backup


class Programs:
    """Stands for the programs of the container, with the exit code of each one."""

    def __init__(self, codes: dict[str, int], objects: bytes = b"0\n") -> None:
        self.codes, self.objects, self.ran = codes, objects, list[str]()

    def __call__(
        self, command: list[str], stdout: IO[bytes] | None = None, **_: object
    ) -> subprocess.CompletedProcess[bytes]:
        program = command[command.index("postgres") + 1]
        self.ran.append(program)
        if program == "pg_dump":
            assert stdout is not None
            stdout.write(b"content")
        output = self.objects if program == "psql" else b""
        return subprocess.CompletedProcess(command, self.codes.get(program, 0), output, b"reason")


def run_with(monkeypatch: pytest.MonkeyPatch, programs: Programs) -> Programs:
    monkeypatch.setattr(subprocess, "run", programs)
    return programs


def saved(folder: Path) -> Path:
    path = folder / "one.dump"
    path.write_bytes(b"content")
    digest = hashlib.sha256(b"content").hexdigest()
    (folder / "one.dump.sha256").write_text(f"{digest}\n", encoding="utf-8")
    return path


def test_a_backup_has_its_checksum(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    programs = run_with(monkeypatch, Programs({}))
    path = postgres_backup.back_up(("compose",), tmp_path / "backups")
    assert path.read_bytes() == b"content"
    checksum = path.with_name(f"{path.name}.sha256").read_text(encoding="utf-8").strip()
    assert checksum == hashlib.sha256(b"content").hexdigest()
    assert programs.ran == ["pg_dump", "pg_restore"]


@pytest.mark.parametrize("program", ["pg_dump", "pg_restore"])
def test_a_backup_that_fails_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, program: str
) -> None:
    run_with(monkeypatch, Programs({program: 1}))
    with pytest.raises(postgres_backup.BackupError, match=rf"{program} failed\. reason"):
        postgres_backup.back_up(("compose",), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_wrong_file_never_reaches_the_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    programs = run_with(monkeypatch, Programs({}))
    path = saved(tmp_path)
    path.write_bytes(b"conten")
    with pytest.raises(postgres_backup.BackupError, match="cut or changed"):
        postgres_backup.restore(path, ("compose",))
    postgres_backup.checksum_file(path).unlink()
    with pytest.raises(postgres_backup.BackupError, match="have to be there"):
        postgres_backup.restore(path, ("compose",))
    with pytest.raises(postgres_backup.BackupError, match="have to be there"):
        postgres_backup.restore(tmp_path / "missing.dump", ("compose",))
    assert programs.ran == []


def test_a_database_with_something_in_it_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    programs = run_with(monkeypatch, Programs({}, objects=b"1\n"))
    with pytest.raises(postgres_backup.BackupError, match="not empty"):
        postgres_backup.restore(saved(tmp_path), ("compose",))
    assert programs.ran == ["psql"]


def test_a_restore_that_fails_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    programs = run_with(monkeypatch, Programs({"pg_restore": 1}))
    with pytest.raises(postgres_backup.BackupError, match=r"pg_restore failed\. reason"):
        postgres_backup.restore(saved(tmp_path), ("compose",))
    assert programs.ran == ["psql", "pg_restore"]
