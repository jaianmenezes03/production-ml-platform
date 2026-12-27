"""Check that the documentation is linked, sized and structured as agreed."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
MAX_LINES = {"docs/STATE.md": 60, "CONTRIBUTING.md": 100}
STATE_SECTIONS = ["Done", "In progress", "Next step", "Blocked", "Decisions to remember"]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+[^)]*)?\)")
TASK = re.compile(r"- \[([ x~])\] \*\*(.+?)\*\*")
ADR_TITLE = re.compile(r"# ADR-(\d{3}): \S")
ADR_STATUS = re.compile(r"^Status: (proposed|accepted|superseded by ADR-\d{3})$", re.M)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def documents(root: Path) -> list[Path]:
    roots = [root / "README.md", root / "CONTRIBUTING.md", root / "data" / "README.md"]
    return roots + sorted((root / "docs").rglob("*.md"))


def section(text: str, title: str) -> str:
    match = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return match.group(1).strip() if match else ""


def check_links(root: Path) -> list[str]:
    return [
        f"{path.relative_to(root).as_posix()}: link to missing file {target}, fix the path"
        for path in documents(root)
        for target in LINK.findall(read(path))
        if not target.startswith(("http://", "https://", "#", "mailto:"))
        and not (path.parent / target.partition("#")[0]).exists()
    ]


def check_sizes(root: Path) -> list[str]:
    counts = {name: len(read(root / name).splitlines()) for name in MAX_LINES}
    return [
        f"{name}: {count} lines, the limit is {MAX_LINES[name]}. Remove stale lines"
        for name, count in counts.items()
        if count > MAX_LINES[name]
    ]


def check_state(root: Path) -> list[str]:
    found = re.findall(r"^## (.+)$", read(root / "docs/STATE.md"), re.M)
    if found == STATE_SECTIONS:
        return []
    return [f"docs/STATE.md: sections must be {', '.join(STATE_SECTIONS)}, in this order"]


def check_adrs(root: Path) -> list[str]:
    problems = []
    for path in sorted((root / "docs/adr").glob("[0-9]*.md")):
        text = read(path)
        title = ADR_TITLE.match(text)
        if not title or title.group(1) != path.name[:3]:
            problems.append(
                f"docs/adr/{path.name}: title must start with '# ADR-{path.name[:3]}: '"
            )
        if not ADR_STATUS.search(text):
            problems.append(f"docs/adr/{path.name}: set a valid Status, see template.md")
    return problems


def check_plans(root: Path) -> list[str]:
    problems = []
    active = []
    for path in sorted((root / "docs/plans").glob("*.md")):
        for block in re.split(r"^(?=- \[)", read(path), flags=re.M)[1:]:
            task = TASK.match(block)
            if not task:
                problems.append(f"docs/plans/{path.name}: task must look like '- [ ] **1. Name.**'")
                continue
            status, name = task.groups()
            body = block.partition("\n\n")[0]
            if "Check:" not in body:
                problems.append(f"docs/plans/{path.name}: '{name}' needs a 'Check:'")
            if status == "x" and "Evidence:" not in body:
                problems.append(f"docs/plans/{path.name}: '{name}' is done without 'Evidence:'")
            if status == "~":
                active.append(name)
    if len(active) > 1:
        problems.append(f"docs/plans: work on one task at a time, found {', '.join(active)}")
    return problems


CHECKS = (check_links, check_sizes, check_state, check_adrs, check_plans)


def find_problems(root: Path) -> list[str]:
    return [problem for check in CHECKS for problem in check(root)]


def main() -> int:
    problems = find_problems(ROOT)
    sys.stderr.writelines(f"{problem}\n" for problem in problems)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
