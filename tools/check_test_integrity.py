"""Stop a change from passing by removing tests or loosening the gates."""

import argparse
import ast
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

SUPPRESSION = re.compile(
    r"#\s*(?:(?:ruff:\s*|flake8:\s*)?noqa|mypy:|nosec|type:\s*ignore)"
    r"|#\s*(?:pragma:\s*no cover|gitleaks:\s*allow)"
    r"|\bmark\.(?:skip|skipif|xfail)\b|\bpytest\.(?:skip|xfail|importorskip)\("
)
# A new workflow can run with more permissions or skip a check, so adding one is a gate change too.
STRICT_GATE_PATHS = (".pre-commit-config.yaml", ".github/workflows")
# A new script here does nothing until a gate calls it.
EDIT_ONLY_GATE_PATHS = ("tools",)
# These override pyproject.toml or the secret scan, so even a new one is a gate change.
GATE_CONFIGS = {
    ".gitleaks.toml",
    ".gitleaksignore",
    ".importlinter",
    ".mypy.ini",
    ".pytest.ini",
    ".pytest.toml",
    ".ruff.toml",
    "mypy.ini",
    "pytest.ini",
    "pytest.toml",
    "ruff.toml",
    "setup.cfg",
    "tox.ini",
}


def git(root: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments], cwd=root, capture_output=True, text=True, encoding="utf-8", check=True
    )
    return result.stdout


def test_names(root: Path, revision: str) -> Counter[str]:
    names: Counter[str] = Counter()
    for path in git(root, "ls-tree", "-r", "--name-only", revision, "--", "tests").splitlines():
        if path.endswith(".py"):
            tree = ast.parse(git(root, "show", f"{revision}:{path}"), filename=path)
            names.update(
                node.name
                for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
                and node.name.startswith("test_")
            )
    return names


def changed_gates(root: Path, start: str, head: str) -> list[str]:
    strict = git(root, "diff", "--name-only", start, head, "--", *STRICT_GATE_PATHS)
    edited = git(
        root, "diff", "--name-only", "--diff-filter=a", start, head, "--", *EDIT_ONLY_GATE_PATHS
    )
    everything = git(root, "diff", "--name-only", "--no-renames", start, head).splitlines()
    configs = {path for path in everything if PurePosixPath(path).name in GATE_CONFIGS}
    return sorted(configs.union(strict.splitlines(), edited.splitlines()))


def tool_settings(root: Path, revision: str) -> dict[str, Any]:
    project = tomllib.loads(git(root, "show", f"{revision}:pyproject.toml"))
    settings: dict[str, Any] = project.get("tool", {})
    return settings


def find_problems(root: Path, base: str, head: str = "HEAD") -> list[str]:
    start = git(root, "merge-base", base, head).strip()
    problems = [
        f"Test removed or renamed: {name}"
        for name in sorted((test_names(root, start) - test_names(root, head)).elements())
    ]
    added = git(root, "diff", "-U0", start, head).splitlines()
    problems += [
        f"New suppression: {line[1:].strip()}"
        for line in added
        if line.startswith("+") and SUPPRESSION.search(line)
    ]
    problems += [f"Gate changed: {path}" for path in changed_gates(root, start, head)]
    if tool_settings(root, start) != tool_settings(root, head):
        problems.append("Gate changed: [tool] settings in pyproject.toml")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--head", default="HEAD")
    arguments = parser.parse_args()
    problems = find_problems(Path.cwd(), arguments.base, arguments.head)
    if problems:
        problems.append("If this is intended, the repository owner adds the 'gate-change' label")
    sys.stderr.writelines(f"{problem}\n" for problem in problems)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
