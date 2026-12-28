"""Stop a change from passing by removing tests or loosening the gates."""

import argparse
import ast
import json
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
# The same for the console. Its comments and its calls look different from the ones of Python.
SCRIPT_SUPPRESSION = re.compile(
    r"\beslint-disable|@ts-(?:ignore|expect-error|nocheck)\b|\bprettier-ignore\b"
    r"|\b(?:v8|c8|istanbul)\s+ignore\b"
    r"|\b(?:test|it|describe|suite)\b[\w.]*\.(?:skip|skipIf|runIf|only|todo|fixme|fails?|slow)\b"
    r"|\b(?:xit|xtest|xdescribe|fit|fdescribe)\s*\("
    r"|\.disableRules\("
)
SCRIPTS = tuple(f"*.{ending}" for ending in ("ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs"))
# Only where Vitest and Playwright look, because a test moved elsewhere never runs.
SCRIPT_TEST = re.compile(r"^frontend/(?:src/.+\.test\.tsx?|e2e/.+\.(?:test|spec)\.[cm]?[jt]sx?)$")
# The text of a string is kept, so that an address inside one does not start a comment.
STRING_OR_COMMENT = re.compile(
    r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*.*?\*/""", re.S
)
SCRIPT_TEST_CALL = re.compile(r"(?<![\w.$])(?:test|it)(\.each)?\s*\(")
# These can loosen the checks of the console, so even a new one is a gate change.
SCRIPT_CONFIG = re.compile(
    r"(?:eslint|prettier|vitest|vite|playwright)\.(?:config|workspace)\..+"
    r"|\.(?:eslint|prettier)(?:rc|ignore).*|tsconfig.*\.json|\.npmrc|\.pnpmfile\..+|pnpm-workspace\.yaml"
)
# The rest of a package file has the commands that the checks run.
DEPENDENCIES = {"dependencies", "devDependencies"}
# A new workflow can run with more permissions or skip a check, so adding one is a gate change too.
STRICT_GATE_PATHS = (".pre-commit-config.yaml", ".github/workflows")
# A new script here does nothing until a gate calls it.
EDIT_ONLY_GATE_PATHS = ("tools", "frontend/tools")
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


def script_test_names(source: str) -> Counter[str]:
    """Names given to `test`, `it` and their `each`, without the ones in comments."""
    strings: list[str] = []

    def keep(match: re.Match[str]) -> str:
        if match.group(1) is None:
            return " "
        strings.append(match.group(1)[1:-1])
        return f"\0{len(strings) - 1}\0"

    text = STRING_OR_COMMENT.sub(keep, source)
    names: Counter[str] = Counter()
    for call in SCRIPT_TEST_CALL.finditer(text):
        position = call.end()
        if call.group(1):
            depth = 1
            while depth and position < len(text):
                depth += {"(": 1, ")": -1}.get(text[position], 0)
                position += 1
        name = re.compile(r"[\s(]*\0(\d+)\0").match(text, position)
        if name:
            names[strings[int(name.group(1))]] += 1
    return names


def console_test_names(root: Path, revision: str) -> Counter[str]:
    names: Counter[str] = Counter()
    for path in git(root, "ls-tree", "-r", "--name-only", revision).splitlines():
        if SCRIPT_TEST.search(path):
            names.update(script_test_names(git(root, "show", f"{revision}:{path}")))
    return names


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
    configs = {
        path
        for path in everything
        if (name := PurePosixPath(path).name) in GATE_CONFIGS or SCRIPT_CONFIG.fullmatch(name)
    }
    return sorted(configs.union(strict.splitlines(), edited.splitlines()))


def tool_settings(root: Path, revision: str) -> dict[str, Any]:
    project = tomllib.loads(git(root, "show", f"{revision}:pyproject.toml"))
    settings: dict[str, Any] = project.get("tool", {})
    return settings


def package_settings(root: Path, revision: str, path: str) -> dict[str, Any] | None:
    """What a package file says, apart from its dependencies. None if there is no such file."""
    if not git(root, "ls-tree", "--name-only", revision, "--", path):
        return None
    package: dict[str, Any] = json.loads(git(root, "show", f"{revision}:{path}"))
    return {key: value for key, value in package.items() if key not in DEPENDENCIES}


def changed_packages(root: Path, start: str, head: str) -> list[str]:
    paths = git(root, "ls-tree", "-r", "--name-only", start).splitlines()
    return [
        path
        for path in paths
        if PurePosixPath(path).name == "package.json"
        and package_settings(root, start, path) != package_settings(root, head, path)
    ]


def find_problems(root: Path, base: str, head: str = "HEAD") -> list[str]:
    start = git(root, "merge-base", base, head).strip()
    problems = [
        f"Test removed or renamed: {name}"
        # Apart, so that a test of one language never stands for one of the other.
        for find_names in (test_names, console_test_names)
        for name in sorted((find_names(root, start) - find_names(root, head)).elements())
    ]
    added = git(root, "diff", "-U0", start, head).splitlines()
    problems += [
        f"New suppression: {line[1:].strip()}"
        for line in added
        if line.startswith("+") and SUPPRESSION.search(line)
    ]
    scripts = git(root, "diff", "-U0", start, head, "--", *SCRIPTS).splitlines()
    problems += [
        f"New suppression: {line[1:].strip()}"
        for line in scripts
        if line.startswith("+") and SCRIPT_SUPPRESSION.search(line)
    ]
    problems += [f"Gate changed: {path}" for path in changed_gates(root, start, head)]
    problems += [
        f"Gate changed: settings or commands in {path}"
        for path in changed_packages(root, start, head)
    ]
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
