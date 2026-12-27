from pathlib import Path

import pytest

from check_docs import find_problems, section

STATE = """# State

## Done

- Base

## In progress

## Next step

- Validation

## Blocked

## Decisions to remember
"""
VALID = {
    "README.md": "[state](docs/STATE.md) [web](https://example.com) [top](#top)\n",
    "CONTRIBUTING.md": "# Contributing\n",
    "data/README.md": "# Data\n",
    "docs/STATE.md": STATE,
    "docs/adr/001-choice.md": "# ADR-001: Choice\n\nStatus: accepted\n",
    "docs/plans/phase-1.md": (
        "# Plan\n\n- [x] **1. First.** Check: runs. Evidence: test_first\n"
        "- [~] **2. Second.** Check: runs.\n- [ ] **3. Third.** Check: runs.\n"
    ),
}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for name, text in VALID.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def test_accepts_valid_documentation(root: Path) -> None:
    assert find_problems(root) == []


@pytest.mark.parametrize(
    ("name", "old", "new", "expected"),
    [
        ("README.md", "docs/STATE.md", "docs/GONE.md", "missing file docs/GONE.md"),
        ("README.md", "(docs/STATE.md)", '(docs/GONE.md "State")', "missing file docs/GONE.md"),
        ("docs/STATE.md", "- Base", "- Base\n" * 60, "the limit is 60"),
        ("docs/STATE.md", "## Blocked", "## Other", "sections must be"),
        ("docs/adr/001-choice.md", "ADR-001", "ADR-002", "title must start with"),
        ("docs/adr/001-choice.md", "accepted", "maybe", "set a valid Status"),
        ("docs/plans/phase-1.md", " Evidence: test_first", "", "done without 'Evidence:'"),
        ("docs/plans/phase-1.md", "[ ]", "[~]", "one task at a time"),
        ("docs/plans/phase-1.md", "Third.** Check: runs.", "Third.**", "needs a 'Check:'"),
        ("docs/plans/phase-1.md", "**3. Third.**", "Third", "task must look like"),
    ],
)
def test_reports_each_problem(root: Path, name: str, old: str, new: str, expected: str) -> None:
    text = VALID[name]
    assert old in text
    (root / name).write_text(text.replace(old, new), encoding="utf-8")
    problems = find_problems(root)
    assert len(problems) == 1
    assert expected in problems[0]


def test_reads_one_section() -> None:
    assert section(STATE, "Next step") == "- Validation"
    assert section(STATE, "Blocked") == ""
