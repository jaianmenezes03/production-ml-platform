import json
import subprocess
from pathlib import Path

import pytest

from check_test_integrity import find_problems, script_test_names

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


PACKAGE = {"scripts": {"test": "vitest run"}, "dependencies": {"react": "1"}}
PAGE_TEST = """import { test } from "vitest";
test("shows the cost", () => {});
test.each([
  ["a (b", 1],
])("refuses %s", (name) => {});
"""


@pytest.fixture
def console(root: Path) -> Path:
    """A main that already has the console."""
    git(root, "checkout", "main")
    files = {
        "frontend/package.json": json.dumps(PACKAGE),
        "frontend/src/page.test.tsx": PAGE_TEST,
        "frontend/tools/size.mjs": "const LIMIT = 1;\n",
        "frontend/tsconfig.json": "{}\n",
    }
    commit(root, files)
    git(root, "checkout", "-b", "console")
    return root


def test_names_of_script_tests_are_found() -> None:
    source = """
    // test("in a comment", () => {});
    /* it("in a block", () => {}); */
    const address = "http://example.com"; it('after an address', () => {});
    for (const path of PATHS) { test(`${path} opens`, async () => {}); }
    test.each(cases)("with (parentheses)", () => {});
    test.each([[")", "x"]])(
      "on its own line",
      () => {},
    );
    pattern.test("not a test");
    submit("not a test");
    test.describe("not a test", () => {});
    test("shared", () => {});
    test("shared", () => {});
    """
    assert script_test_names(source) == {
        "after an address": 1,
        "${path} opens": 1,
        "with (parentheses)": 1,
        "on its own line": 1,
        "shared": 2,
    }


def test_accepts_new_code_tests_and_dependencies_of_the_console(console: Path) -> None:
    (console / "frontend/src/page.test.tsx").unlink()
    package = {**PACKAGE, "dependencies": {"react": "2"}, "devDependencies": {"vitest": "1"}}
    commit(
        console,
        {
            "frontend/package.json": json.dumps(package),
            "frontend/src/moved.test.tsx": PAGE_TEST + 'test("another", () => {});\n',
            "frontend/src/only.ts": "export const only = items.only;\n",
            "frontend/tools/other.mjs": "export {};\n",
            "docs/tests.md": "Never use test" + ".skip or eslint" + "-disable.\n",
        },
    )
    assert find_problems(console, "main") == []


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        (
            "frontend/src/page.test.tsx",
            PAGE_TEST.replace('test("shows', '// test("shows'),
            "Test removed or renamed: shows the cost",
        ),
        (
            "frontend/src/page.test.tsx",
            PAGE_TEST.replace("refuses %s", "accepts %s"),
            "Test removed or renamed: refuses %s",
        ),
        ("frontend/src/a.ts", "// eslint" + "-disable-next-line\n", "New suppression"),
        ("frontend/src/a.tsx", "// @ts" + "-expect-error\n", "New suppression"),
        ("frontend/src/a.ts", "// @ts" + "-ignore\n", "New suppression"),
        ("frontend/src/a.ts", "// prettier" + "-ignore\n", "New suppression"),
        ("frontend/src/a.ts", "/* v8 " + "ignore next */\n", "New suppression"),
        ("frontend/e2e/b.spec.ts", "test" + ".skip('x', () => {});\n", "New suppression"),
        ("frontend/e2e/b.spec.ts", "test.describe" + ".only('x', f);\n", "New suppression"),
        ("frontend/src/b.test.ts", "it" + ".skipIf(true)('x', f);\n", "New suppression"),
        ("frontend/src/b.test.ts", "x" + "it('x', f);\n", "New suppression"),
        ("frontend/e2e/b.spec.ts", "new Axe()" + ".disableRules(['x']);\n", "New suppression"),
        ("frontend/tsconfig.json", '{"strict": false}\n', "Gate changed: frontend/tsconfig.json"),
        ("frontend/src/tsconfig.app.json", "{}\n", "Gate changed: frontend/src/tsconfig.app"),
        ("frontend/eslint.config.js", "export default [];\n", "Gate changed: frontend/eslint"),
        ("frontend/vitest.config.ts", "export default {};\n", "Gate changed: frontend/vitest"),
        ("frontend/vite.config.ts", "export default {};\n", "Gate changed: frontend/vite"),
        ("frontend/playwright.config.ts", "export {};\n", "Gate changed: frontend/playwright"),
        ("frontend/.prettierignore", "src\n", "Gate changed: frontend/.prettierignore"),
        ("frontend/pnpm-workspace.yaml", "a: 1\n", "Gate changed: frontend/pnpm-workspace"),
        ("frontend/tools/size.mjs", "const LIMIT = 9;\n", "Gate changed: frontend/tools/size"),
        (
            "frontend/package.json",
            json.dumps({**PACKAGE, "scripts": {"test": "true"}}),
            "Gate changed: settings or commands in frontend/package.json",
        ),
        (
            "frontend/package.json",
            json.dumps({**PACKAGE, "eslintConfig": {}}),
            "Gate changed: settings or commands in frontend/package.json",
        ),
    ],
)
def test_reports_each_problem_of_the_console(
    console: Path, name: str, text: str, expected: str
) -> None:
    commit(console, {name: text})
    problems = find_problems(console, "main")
    assert len(problems) == 1
    assert problems[0].startswith(expected)


def test_reports_a_package_file_that_was_removed(console: Path) -> None:
    (console / "frontend/package.json").unlink()
    commit(console, {})
    assert find_problems(console, "main") == [
        "Gate changed: settings or commands in frontend/package.json"
    ]
