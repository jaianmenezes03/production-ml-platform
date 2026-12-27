"""Stop a change from passing by removing tests or loosening the gates."""

import argparse
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

TEST = re.compile(r"def (test_\w+)")
SUPPRESSION = re.compile(
    r"#\s*(?:noqa|nosec|type:\s*ignore|pragma:\s*no cover|gitleaks:\s*allow)"
    r"|\bmark\.(?:skip|skipif|xfail)\b|\bpytest\.(?:skip|xfail|importorskip)\("
)
GATE_PATHS = ("tools", ".pre-commit-config.yaml", ".github/workflows")


def git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments], cwd=root, capture_output=True, text=True, encoding="utf-8", check=True
    )
    return result.stdout


def test_names(root: Path, revision: str) -> set[str]:
    names = set()
    for path in git(root, "ls-tree", "-r", "--name-only", revision, "--", "tests").splitlines():
        if path.endswith(".py"):
            names.update(TEST.findall(git(root, "show", f"{revision}:{path}")))
    return names


def tool_settings(root: Path, revision: str) -> dict[str, Any]:
    project = tomllib.loads(git(root, "show", f"{revision}:pyproject.toml"))
    settings: dict[str, Any] = project.get("tool", {})
    return settings


def find_problems(root: Path, base: str, head: str = "HEAD") -> list[str]:
    start = git(root, "merge-base", base, head).strip()
    problems = [
        f"Test removed or renamed: {name}"
        for name in sorted(test_names(root, start) - test_names(root, head))
    ]
    added = git(root, "diff", "-U0", start, head, "--", "*.py").splitlines()
    problems += [
        f"New suppression: {line[1:].strip()}"
        for line in added
        if line.startswith("+") and SUPPRESSION.search(line)
    ]
    changed = git(root, "diff", "--name-only", "--diff-filter=a", start, head, "--", *GATE_PATHS)
    problems += [f"Gate changed: {path}" for path in changed.splitlines()]
    if tool_settings(root, start) != tool_settings(root, head):
        problems.append("Gate changed: [tool] settings in pyproject.toml")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    problems = find_problems(Path.cwd(), parser.parse_args().base)
    if problems:
        problems.append("If this is intended, the repository owner adds the 'gate-change' label")
    sys.stderr.writelines(f"{problem}\n" for problem in problems)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
