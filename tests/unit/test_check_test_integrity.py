import subprocess
from pathlib import Path

import pytest

from check_test_integrity import find_problems

FILES = {
    "pyproject.toml": '[project]\nname = "x"\n\n[tool.mypy]\nstrict = true\n',
    "tools/gate.py": "LIMIT = 1\n",
    "tests/test_a.py": "def test_a() -> None:\n    pass\n",
}


def git(root: Path, *arguments: str) -> None:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", *identity, *arguments], cwd=root, check=True, capture_output=True)


def commit(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-m", "change")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-b", "main")
    commit(tmp_path, FILES)
    git(tmp_path, "checkout", "-b", "work")
    return tmp_path


def test_accepts_new_code_tests_and_dependencies(root: Path) -> None:
    project = FILES["pyproject.toml"].replace('name = "x"', 'name = "x"\ndependencies = ["y"]')
    moved = {"tests/unit/test_b.py": FILES["tests/test_a.py"] + "\n\ndef test_b() -> None: ...\n"}
    (root / "tests/test_a.py").unlink()
    commit(root, {"pyproject.toml": project, "tools/new.py": "A = 1\n", **moved})
    assert find_problems(root, "main") == []


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("tests/test_a.py", "", "Test removed or renamed: test_a"),
        ("src/a.py", "x = 1  # " + "noqa\n", "New suppression"),
        ("src/a.py", "x = 1  # type" + ": ignore[misc]\n", "New suppression"),
        ("tests/test_b.py", "@pytest.mark" + ".skip\ndef test_b(): ...\n", "New suppression"),
        (
            "tests/test_a.py",
            "# def test_a() -> None:\n#     pass\n",
            "Test removed or renamed: test_a",
        ),
        ("src/a.py", "# ruff" + ": noqa\n", "New suppression"),
        ("src/a.py", "# mypy" + ": ignore-errors\n", "New suppression"),
        ("config.yaml", "key: abc # gitleaks" + ":allow\n", "New suppression"),
        ("pytest.ini", "[pytest]\n", "Gate changed: pytest.ini"),
        (".gitleaks.toml", "[allowlist]\n", "Gate changed: .gitleaks.toml"),
        ("src/ruff.toml", "line-length = 200\n", "Gate changed: src/ruff.toml"),
        ("tools/gate.py", "LIMIT = 9\n", "Gate changed: tools/gate.py"),
        (".github/workflows/new.yml", "on: push\n", "Gate changed: .github/workflows/new.yml"),
        (".pre-commit-config.yaml", "repos: []\n", "Gate changed: .pre-commit-config.yaml"),
        ("pyproject.toml", "[tool.mypy]\nstrict = false\n", "Gate changed: [tool]"),
    ],
)
def test_reports_each_problem(root: Path, name: str, text: str, expected: str) -> None:
    commit(root, {name: text})
    problems = find_problems(root, "main")
    assert len(problems) == 1
    assert problems[0].startswith(expected)


def test_reports_a_removed_test_that_shares_its_name(root: Path) -> None:
    git(root, "checkout", "main")
    commit(root, {"tests/test_b.py": FILES["tests/test_a.py"]})
    git(root, "checkout", "-b", "other")
    commit(root, {"tests/test_b.py": ""})
    assert find_problems(root, "main") == ["Test removed or renamed: test_a"]
