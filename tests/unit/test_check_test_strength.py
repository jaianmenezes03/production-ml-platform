import subprocess
from pathlib import Path

import pytest

from check_test_strength import changed_lines, changes, main, survivors

SOURCE = """LIMITS = {"a": 1, "b": 2}


def check(value: int) -> int:
    if value > 3 or value < 0:
        raise ValueError("out of range")
    return value
"""
STRONG = """import pytest
from limits import LIMITS, check


def test_all() -> None:
    assert LIMITS == {"a": 1, "b": 2}
    assert [check(0), check(3)] == [0, 3]
    for value in (-1, 4):
        with pytest.raises(ValueError):
            check(value)
"""
WEAK = """from limits import check


def test_one() -> None:
    assert check(1) == 1
"""


def project(root: Path, test: str) -> Path:
    for name, text in {
        "src/limits.py": SOURCE,
        "tests/test_limits.py": test,
        "pyproject.toml": "[tool.pytest.ini_options]\n",
    }.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def test_each_change_is_made_alone() -> None:
    found = changes("src/limits.py", SOURCE)
    assert sorted((change.line, change.what) for change in found) == [
        (1, "entry 1 removed"),
        (1, "entry 2 removed"),
        (5, "and swapped with or"),
        (5, "check never fails"),
        (5, "comparison changed"),
        (5, "comparison changed"),
    ]
    assert len({change.text for change in found}) == len(found)
    assert [change.line for change in changes("src/limits.py", SOURCE, {1})] == [1, 1]


def test_only_a_strong_test_notices_every_change(tmp_path: Path) -> None:
    found = changes("src/limits.py", SOURCE)
    assert survivors(project(tmp_path / "strong", STRONG), found, workers=3) == []
    weak = project(tmp_path / "weak", WEAK)
    # Swapping "or" with "and" and moving a limit do not affect the value 1 either.
    assert survivors(weak, found, workers=3) == found
    assert (weak / "src/limits.py").read_text(encoding="utf-8") == SOURCE


def test_code_without_tests_and_failing_tests_are_reported(tmp_path: Path) -> None:
    found = changes("src/limits.py", SOURCE)[:1]
    assert survivors(project(tmp_path / "none", "def test_x() -> None: ...\n"), found, 1) == found
    broken = project(tmp_path / "broken", "import limits\n\ndef test_x() -> None:\n    assert 0\n")
    with pytest.raises(RuntimeError, match="already fail"):
        survivors(broken, found, 1)


def test_the_copy_has_the_settings_that_tests_read(tmp_path: Path) -> None:
    root = project(
        tmp_path / "project",
        "from pathlib import Path\n\nimport limits\n\n"
        "def test_x() -> None:\n    assert Path('configs/limits.yaml').is_file()\n",
    )
    (root / "configs").mkdir()
    (root / "configs/limits.yaml").touch()
    found = list(changes("src/limits.py", SOURCE, None))
    assert survivors(root, found, 1) == found


def test_only_changed_lines_are_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def git(*arguments: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run(["git", *identity, *arguments], cwd=root, check=True, capture_output=True)

    root = project(tmp_path, STRONG)
    git("init", "-b", "main")
    git("add", "-A")
    git("commit", "-m", "start")
    git("checkout", "-b", "work")
    (root / "src/limits.py").write_text(SOURCE + "\n\nEXTRA = {1: 1, 2: 2}\n", encoding="utf-8")
    git("commit", "-am", "change")
    assert changed_lines(root, "main") == {"src/limits.py": {8, 9, 10}}
    monkeypatch.chdir(root)
    monkeypatch.setattr("sys.argv", ["check_test_strength.py", "--base", "main"])
    assert main() == 1
    assert "2 of 2 changes tried, 2 not noticed" in capsys.readouterr().out


def run(root: Path, monkeypatch: pytest.MonkeyPatch, *arguments: str) -> int:
    monkeypatch.chdir(root)
    monkeypatch.setattr("sys.argv", ["check_test_strength.py", *arguments])
    return main()


def test_an_absolute_path_never_touches_the_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project(tmp_path / "project", WEAK)
    source = root / "src/limits.py"
    written = []
    original = Path.write_text

    def record(path: Path, *arguments: str, **options: str) -> int:
        written.append(path)
        return original(path, *arguments, **options)

    monkeypatch.setattr(Path, "write_text", record)
    assert run(root, monkeypatch, str(source)) == 1
    assert written
    assert source not in written
    with pytest.raises(ValueError, match="relative"):
        survivors(root, changes(str(source), SOURCE), 1)
    outside = tmp_path / "other.py"
    original(outside, SOURCE, encoding="utf-8")
    with pytest.raises(SystemExit):
        run(root, monkeypatch, str(outside))


def test_changes_left_out_are_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path, STRONG)
    assert run(root, monkeypatch, "src/limits.py") == 0
    assert "6 of 6 changes tried" in capsys.readouterr().out
    assert run(root, monkeypatch, "src/limits.py", "--limit", "2") == 0
    assert "4 were not tried" in capsys.readouterr().out
