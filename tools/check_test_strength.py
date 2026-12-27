"""Break the code in small ways and list the changes that no test notices.

Only tests that name the changed module run. A surviving change is a question, not always a defect.
Another test may notice it, or it may have no effect.
"""

import argparse
import ast
import copy
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from queue import Queue

# Over the limit counts as a failure, so it stays far above the slowest related tests.
SECONDS_PER_RUN = 300
COMPARISONS: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
}


@dataclass(frozen=True)
class Change:
    path: str
    line: int
    what: str
    text: str


def _edits(node: ast.AST) -> Iterator[tuple[str, ast.AST]]:
    """Each edit gets its own copy of the node."""
    if isinstance(node, ast.If) and any(isinstance(item, ast.Raise) for item in node.body):
        edited = copy.deepcopy(node)
        edited.test = ast.Constant(value=False)
        yield "check never fails", edited
    if isinstance(node, ast.Assert):
        yield "assert removed", ast.Pass()
    if isinstance(node, ast.Compare) and type(node.ops[0]) in COMPARISONS:
        compare = copy.deepcopy(node)
        compare.ops[0] = COMPARISONS[type(node.ops[0])]()
        yield "comparison changed", compare
    if isinstance(node, ast.BoolOp):
        logic = copy.deepcopy(node)
        logic.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        yield "and swapped with or", logic
    if isinstance(node, ast.Dict) and len(node.keys) > 1:
        for position in range(len(node.keys)):
            entries = copy.deepcopy(node)
            del entries.keys[position], entries.values[position]
            yield f"entry {position + 1} removed", entries


class _Replace(ast.NodeTransformer):
    def __init__(self, old: ast.AST, new: ast.AST) -> None:
        self.old, self.new = old, new

    def visit(self, node: ast.AST) -> ast.AST:
        if node is self.old:
            return ast.copy_location(self.new, node)
        return self.generic_visit(node)


def changes(path: str, source: str, lines: set[int] | None = None) -> list[Change]:
    found = []
    tree = ast.parse(source)
    for node in list(ast.walk(tree)):
        line = getattr(node, "lineno", 0)
        if lines is not None and line not in lines:
            continue
        for what, new in _edits(node):
            edited = _Replace(node, new).visit(tree)
            found.append(Change(path, line, what, ast.unparse(ast.fix_missing_locations(edited))))
            _Replace(new, node).visit(tree)
    return found


def inside(root: Path, path: str) -> str:
    """Relative to the project. An absolute path would lead out of the copy, to the real file."""
    try:
        return (root / path).resolve(strict=True).relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        raise SystemExit(f"{path} is not a file of this project") from None


def changed_lines(root: Path, base: str) -> dict[str, set[int]]:
    diff = subprocess.run(
        ["git", "diff", "-U0", "--no-renames", f"{base}...HEAD", "--", "src"],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    found: dict[str, set[int]] = {}
    path = ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line.removeprefix("+++ b/")
        elif match := re.match(r"@@ .* \+(\d+)(?:,(\d+))? @@", line):
            start, size = int(match[1]), int(match[2] or 1)
            if path.endswith(".py") and size:
                found.setdefault(path, set()).update(range(start, start + size))
    return found


def related_tests(root: Path, path: str) -> list[str]:
    word = re.compile(rf"\b{re.escape(Path(path).stem)}\b")
    return [
        file.relative_to(root).as_posix()
        for file in sorted((root / "tests").rglob("test_*.py"))
        if word.search(file.read_text(encoding="utf-8"))
    ]


def _passes(folder: Path, tests: Sequence[str]) -> bool:
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"]
    # The copy comes before the installed package, so the changed code is the one that runs.
    paths = os.pathsep.join(str(folder / name) for name in ("src", "tools"))
    try:
        result = subprocess.run(
            [*command, *tests],
            cwd=folder,
            capture_output=True,
            timeout=SECONDS_PER_RUN,
            env={**os.environ, "PYTHONPATH": paths, "PYTHONDONTWRITEBYTECODE": "1"},
            check=False,
        )
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def survivors(root: Path, found: Sequence[Change], workers: int) -> list[Change]:
    """Works on copies, so the project is never modified."""
    if any(inside(root, change.path) != change.path for change in found):
        raise ValueError("Each path must be relative to the project")
    with tempfile.TemporaryDirectory() as name:
        folders: Queue[Path] = Queue()
        for number in range(workers):
            folder = Path(name) / str(number)
            for part in ("src", "tests", "tools", "configs"):
                if (root / part).is_dir():
                    ignore = shutil.ignore_patterns("__pycache__")
                    shutil.copytree(root / part, folder / part, ignore=ignore)
            shutil.copy(root / "pyproject.toml", folder)
            folders.put(folder)
        tests = {path: related_tests(root, path) for path in {change.path for change in found}}

        def survives(change: Change) -> bool:
            if not tests[change.path]:
                return True
            folder = folders.get()
            target = folder / change.path
            original = target.read_bytes()
            try:
                target.write_text(change.text, encoding="utf-8")
                return _passes(folder, tests[change.path])
            finally:
                target.write_bytes(original)
                folders.put(folder)

        first = folders.get()
        for path, files in tests.items():
            if files and not _passes(first, files):
                raise RuntimeError(f"The tests of {path} already fail without any change")
        folders.put(first)
        with ThreadPoolExecutor(workers) as pool:
            results = list(pool.map(survives, found))
    return [change for change, alive in zip(found, results, strict=True) if alive]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", help="whole files, instead of the lines changed")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--limit", type=int, help="try only some, evenly spread")
    parser.add_argument("--workers", type=int, default=4)
    arguments = parser.parse_args()
    root = Path.cwd()
    chosen: dict[str, set[int] | None] = (
        dict.fromkeys(inside(root, path) for path in arguments.paths)
        if arguments.paths
        else dict(changed_lines(root, arguments.base))
    )
    found = [
        change
        for path, lines in chosen.items()
        if (root / path).is_file()
        for change in changes(path, (root / path).read_text(encoding="utf-8"), lines)
    ]
    step = max(1, -(-len(found) // arguments.limit)) if arguments.limit else 1
    tried = found[::step]
    alive = survivors(root, tried, arguments.workers) if tried else []
    for change in alive:
        sys.stdout.write(
            f"{change.path}:{change.line}: {change.what}, and no related test failed\n"
        )
    sys.stdout.write(f"{len(tried)} of {len(found)} changes tried, {len(alive)} not noticed\n")
    if len(tried) < len(found):
        sys.stdout.write(f"{len(found) - len(tried)} were not tried, so nothing is known of them\n")
    return 1 if alive else 0


if __name__ == "__main__":
    raise SystemExit(main())
