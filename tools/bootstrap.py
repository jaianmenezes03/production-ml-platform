"""Show where the project stands and confirm that this machine is ready to work."""

import io
import os
import platform
import subprocess
import sys
from pathlib import Path

from check_docs import section
from fraud_platform.ingestion.download import DEFAULT_TARGET, SPARKOV_SHA256

ROOT = Path(__file__).parents[1]
HOOKS = ("pre-commit", "commit-msg")


def run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False
    )


def show(title: str, body: str) -> None:
    sys.stdout.write(f"\n{title}\n{body or '- Nothing'}\n")


def environment_problems() -> list[str]:
    problems = []
    expected = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    if not platform.python_version().startswith(f"{expected}."):
        problems.append(f"Python {expected} expected. Run 'uv sync'")
    if run("uv", "lock", "--check").returncode:
        problems.append("uv.lock does not match pyproject.toml. Run 'uv lock'")
    hooks = ROOT / run("git", "rev-parse", "--git-path", "hooks").stdout.strip()
    if not all(os.access(hooks / name, os.X_OK) for name in HOOKS):
        problems.append("Git hooks are missing or not executable. Run 'uv run pre-commit install'")
    return problems


def main() -> int:
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    state = (ROOT / "docs/STATE.md").read_text(encoding="utf-8")
    show("Git", run("git", "status", "--short", "--branch").stdout.rstrip())
    show("Recent commits", run("git", "log", "--oneline", "-5").stdout.rstrip())
    for title in ("In progress", "Next step", "Blocked"):
        show(title, section(state, title))
    if not all((ROOT / DEFAULT_TARGET / name).is_file() for name in SPARKOV_SHA256):
        show("Dataset", "- Not downloaded. Run 'uv run poe data'")

    problems = environment_problems()
    if run("uv", "run", "poe", "check").returncode:
        problems.append("A gate failed. Run 'uv run poe check' to see which one")
    show("Problems", "\n".join(f"- {problem}" for problem in problems))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
