"""Require Conventional Commits in the subject line."""

import re
import sys
from pathlib import Path

TYPES = ("feat", "fix", "docs", "refactor", "test", "build", "ci", "perf", "chore", "revert")
MAX_LENGTH = 72
SUBJECT = re.compile(rf"(?:{'|'.join(TYPES)})(?:\([a-z0-9-]+\))?!?: \S.*")


def find_problem(message: str) -> str | None:
    subject = message.partition("\n")[0]
    if not SUBJECT.fullmatch(subject):
        return f"Start the subject with 'feat: ' or another type from {', '.join(TYPES)}"
    if len(subject) > MAX_LENGTH:
        return f"Shorten the subject to {MAX_LENGTH} characters, it has {len(subject)}"
    return None


def main() -> int:
    problem = find_problem(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if problem:
        sys.stderr.write(f"{problem}\n")
    return 1 if problem else 0


if __name__ == "__main__":
    raise SystemExit(main())
