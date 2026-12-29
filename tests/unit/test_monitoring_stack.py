"""The passwords and roles of `tools/monitoring_stack.py`. The rest is in `tests/stack`."""

import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
import yaml

import monitoring_stack

ROOT = Path(__file__).parents[2]


def test_the_passwords_are_long_different_and_kept(tmp_path: Path) -> None:
    folder = tmp_path / "new"
    first = monitoring_stack.write_passwords(folder)
    every = [password for users in first.values() for password in users.values()]
    assert len(set(every)) == 6
    assert {len(password) for password in every} == {64}
    assert monitoring_stack.write_passwords(folder) == first
    assert monitoring_stack.read_passwords(folder) == first


def test_only_a_missing_password_is_created(tmp_path: Path) -> None:
    first = monitoring_stack.write_passwords(tmp_path)
    left = {"clickhouse": first["clickhouse"], "postgres": {"approver": "kept"}}
    (tmp_path / "passwords.json").write_text(json.dumps(left), encoding="utf-8")
    second = monitoring_stack.write_passwords(tmp_path)
    assert second["clickhouse"] == first["clickhouse"]
    assert second["postgres"]["approver"] == "kept"
    assert second["postgres"]["monitoring"] not in ("", first["postgres"]["monitoring"])


def test_other_users_of_the_machine_cannot_read_them(tmp_path: Path) -> None:
    folder = tmp_path / "new"
    monitoring_stack.write_passwords(folder)
    modes = [path.stat().st_mode & 0o777 for path in (folder, folder / "passwords.json")]
    # Windows does not keep these permissions. There the folder has the ones of the user.
    assert modes == ([0o777, 0o666] if sys.platform == "win32" else [0o700, 0o600])


def test_clickhouse_gets_a_hash_for_each_user_that_asks_for_one(tmp_path: Path) -> None:
    passwords = monitoring_stack.write_passwords(tmp_path)["clickhouse"]
    text = (tmp_path / "clickhouse-users.xml").read_text(encoding="utf-8")
    hashes = dict(re.findall(r"<(\w+)>([0-9a-f]{64})</\1>", text))
    assert hashes == {
        user: hashlib.sha256(password.encode()).hexdigest() for user, password in passwords.items()
    }
    settings = yaml.safe_load((ROOT / "configs/clickhouse/users.yaml").read_text(encoding="utf-8"))
    asked = {
        user: values["password_sha256_hex"]["@incl"]
        for user, values in settings["users"].items()
        if "password_sha256_hex" in values
    }
    assert asked == {user: user for user in passwords}


def test_the_file_of_the_hashes_is_changed_in_place(tmp_path: Path) -> None:
    monitoring_stack.write_passwords(tmp_path)
    path = tmp_path / "clickhouse-users.xml"
    before = path.stat().st_ino, path.read_text(encoding="utf-8")
    (tmp_path / "passwords.json").unlink()
    monitoring_stack.write_passwords(tmp_path)
    assert path.stat().st_ino == before[0]
    assert path.read_text(encoding="utf-8") != before[1]


def test_the_passwords_go_only_by_the_standard_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[Sequence[str], str | None]] = []

    def record(command: Sequence[str], text: str | None = None) -> None:
        calls.append((command, text))

    monkeypatch.setattr(monitoring_stack, "run", record)
    monitoring_stack.start(("compose",), tmp_path)
    passwords = monitoring_stack.read_passwords(tmp_path)
    (up, nothing), (psql, script) = calls
    assert nothing is None
    assert up[-3:] == ["postgres", "clickhouse", "prometheus"]
    assert script is not None
    for user, password in passwords["postgres"].items():
        assert f"\\set {user} '{password}'\n" in script
        assert f"ALTER ROLE {user} LOGIN PASSWORD :'{user}';" in script
        assert password not in " ".join([*up, *psql])
    assert not [password for password in passwords["clickhouse"].values() if password in script]


def test_a_command_that_fails_is_an_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refused(*command: object, **options: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 7)

    monkeypatch.setattr(subprocess, "run", refused)
    monkeypatch.setattr(monitoring_stack, "write_passwords", lambda folder: {"postgres": {}})
    assert monitoring_stack.main() == 1
    output = capsys.readouterr()
    assert "failed with 7" in output.err
    assert "Healthy" not in output.out
