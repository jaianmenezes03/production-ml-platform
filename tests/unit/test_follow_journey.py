"""The workflow follows the commands of docs/journey.md, and notices one that breaks."""

import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

import journey
from journey import (
    BLOCKED,
    INSTEAD,
    SAYS,
    SERVERS,
    SKIPPED,
    JourneyError,
    Outcome,
    Shell,
    Step,
    commands_of,
    fill,
    follow,
    is_call,
    problem_of,
    read_journey,
    require_rules,
    serve_commit,
    split_commands,
    start_server,
    table_of,
    values_in,
)

REPOSITORY = Path(__file__).parents[2]
RUN, OTHER_RUN, ATTEMPT = "a" * 32, "b" * 32, "c" * 32
DIGEST = "d" * 64


def bash() -> str:
    """On Windows, the first `bash` can be the one of WSL."""
    if sys.platform != "win32":
        return "bash"
    git = Path(shutil.which("git") or "")
    return str(next(p / "bin/bash.exe" for p in git.parents if (p / "bin/bash.exe").is_file()))


@pytest.fixture
def shell(tmp_path: Path) -> Iterator[Shell]:
    opened = Shell(bash(), tmp_path, os.environ)
    yield opened
    opened.close()


def test_every_command_of_the_page_is_followed() -> None:
    commands, answers = read_journey(REPOSITORY)
    page = (REPOSITORY / "docs/journey.md").read_text(encoding="utf-8")
    blocks = page.partition("## First attempt")[0].split("```bash\n")[1:]
    text = "\n".join(commands)
    for line in "".join(block.partition("```")[0] for block in blocks).splitlines():
        assert line in text
    assert [status for status, _ in answers] == ["200", "200", "422"]
    assert answers[2][1] == ["invalid_request", "amount"]
    assert "uv run mlflow runs describe --run-id <run id>" in commands
    assert "export MLFLOW_TRACKING_URI=http://127.0.0.1:5000" in commands


def test_the_page_says_what_is_checked() -> None:
    page = (REPOSITORY / "docs/journey.md").read_text(encoding="utf-8")
    for words in SAYS.values():
        assert f"`{words.strip()}`" in page
    assert "the second is blocked by three gates and exits with 1" in page
    assert journey.BLOCKED_BY == 3


def test_commands_are_split_where_bash_does() -> None:
    block = (
        "one\n\ncat > file <<'END'\n{text}\n\\\nEND\nask() { curl \\\n  --data; }\nlast < file\n"
    )
    assert split_commands(block) == [
        "one",
        "\ncat > file <<'END'\n{text}\n\\\nEND",
        "ask() { curl \\\n  --data; }",
        "last < file",
    ]


@pytest.mark.parametrize("block", ["cat <<'END'\ntext\n", "one \\\n"])
def test_a_command_without_end_is_refused(block: str) -> None:
    with pytest.raises(JourneyError, match="does not end"):
        split_commands(block)


def test_only_bash_blocks_have_commands() -> None:
    assert commands_of("```bash\none\n```\ntext\n```json\n{}\n```\n```bash\ntwo\n```\n") == [
        "one",
        "two",
    ]


@pytest.mark.parametrize("rule", [*SKIPPED, *SERVERS, *SAYS, BLOCKED])
def test_a_rule_without_its_command_is_refused(rule: str) -> None:
    commands, answers = read_journey(REPOSITORY)
    changed = [command.replace(rule, f"{rule}-renamed") for command in commands]
    with pytest.raises(JourneyError, match="has 0 commands"):
        require_rules(changed, answers)
    with pytest.raises(JourneyError, match="has 2 commands"):
        require_rules([*commands, rule], answers)


def test_each_request_needs_its_answer() -> None:
    commands, answers = read_journey(REPOSITORY)
    with pytest.raises(JourneyError, match="3 requests and 2 answers"):
        require_rules(commands, answers[:2])
    with pytest.raises(JourneyError, match="nothing that can be compared"):
        require_rules(commands, [*answers[:2], ("422", [])])
    assert [is_call(text) for text in ("ask < a", "cat a | ask", "ask() { b; }", "task a")] == [
        True,
        True,
        False,
        False,
    ]


def test_values_go_from_one_command_to_the_next() -> None:
    printed = (
        f"xgboost: validation PR-AUC 0.9 (0.8 to 1.0), simulated cost 10, run {RUN}\n"
        f"logistic_regression: validation PR-AUC 0.5 (0.4 to 0.6), simulated cost 20, "
        f"run {OTHER_RUN}\nversion: fraud-model 12\ndigest: {DIGEST}\nrun: {RUN}\n"
        f"commit: {'e' * 40}\napproved by attempt: {ATTEMPT}\n"
    )
    values = values_in(printed)
    assert values == {
        "run id of xgboost": RUN,
        "run id of logistic_regression": OTHER_RUN,
        "version": "12",
        "digest": DIGEST,
        "run id": RUN,
        "attempt id": ATTEMPT,
    }
    assert fill("pack <version> <digest> < file <<'END'", values) == (
        f"pack 12 {DIGEST} < file <<'END'"
    )
    with pytest.raises(JourneyError, match="no command printed the other"):
        fill("pack <other>", values)


@pytest.mark.parametrize(
    ("command", "outcome", "problem"),
    [
        ("anything", Outcome(0, ""), None),
        ("anything", Outcome(2, ""), "ended with 2"),
        (BLOCKED, Outcome(1, "pass  a: b\nBLOCK a: b\nBLOCK c: d\nBLOCK e: f\n"), None),
        (BLOCKED, Outcome(1, "BLOCK a: b\nBLOCK c: d\n"), "2 gates"),
        (BLOCKED, Outcome(1, "BLOCK a: b\n" * 4), "4 gates"),
        (BLOCKED, Outcome(0, "BLOCK a: b\n" * 3), "ended with 0"),
        ("uv run poe release", Outcome(0, "Running localhost\n"), None),
        ("uv run poe release", Outcome(0, "Not Running it\n"), "did not say Running"),
        (
            "uv run python -m fraud_platform.streaming.histories",
            Outcome(0, "982 histories loaded, 1 already there\n"),
            "did not say 983 histories loaded",
        ),
    ],
)
def test_the_end_of_a_command_is_judged(
    command: str, outcome: Outcome, problem: str | None
) -> None:
    found = problem_of(command, outcome, None)
    assert found is None if problem is None else problem in (found or "")


@pytest.mark.parametrize(
    ("output", "problem"),
    [
        ('{"code": "invalid_request", "field": "amount"}\n422\n', None),
        ('{"code": "invalid_request", "field": "amount"}\n200\n', "status is 200 and not 422"),
        ('{"code": "invalid_request", "field": "time"}\n422\n', "does not have amount"),
        ("\n000\n", "status is 000"),
    ],
)
def test_an_answer_is_compared_with_the_table(output: str, problem: str | None) -> None:
    answer = ("422", ["invalid_request", "amount"])
    found = problem_of("ask < file", Outcome(0, output), answer)
    assert found is None if problem is None else problem in (found or "")


def test_the_shell_keeps_its_state_and_gives_no_input(shell: Shell, tmp_path: Path) -> None:
    (tmp_path / "inside").mkdir()
    assert shell.run("cd inside\nexport NAME=value\nask() { cat; }").status == 0
    assert shell.run('ask; printf "%s in %s" "$NAME" "${PWD##*/}"') == Outcome(0, "value in inside")
    assert shell.run("printf 'text\\n' | (cat; exit 3) | cat") == Outcome(3, "text\n")
    assert shell.run("echo problem >&2; false") == Outcome(1, "problem\n")
    with pytest.raises(JourneyError, match="ended before"):
        shell.run("exit 1")


def test_the_page_stops_at_the_first_problem(shell: Shell, tmp_path: Path) -> None:
    steps = follow(shell, ["echo one", "missing-command --option", "touch after"], [])
    assert [step.worked for step in steps] == [True, False]
    assert "ended with 127" in steps[1].result
    assert not (tmp_path / "after").exists()


def test_a_wrong_answer_stops_it(shell: Shell) -> None:
    commands = ['ask() { printf \'"%s"\\n200\\n\' "$(cat)"; }', "echo approve | ask"]
    assert all(step.worked for step in follow(shell, commands, [("200", ["approve"])]))
    assert not follow(shell, commands, [("200", ["decline"])])[-1].worked


def test_a_skipped_command_shows_its_help(shell: Shell, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(SKIPPED, "tool", "it is slow")
    monkeypatch.setitem(INSTEAD, "tool", "echo instead")
    shell.run('tool() { echo "$@"; [ "$2" = --help ]; }')
    [step] = follow(shell, ["tool value"], [])
    assert (step.worked, step.result) == (True, "Only its help, because it is slow")
    assert not follow(shell, ["tool"], [])[0].worked
    monkeypatch.setitem(INSTEAD, "tool", "false")
    assert not follow(shell, ["tool value"], [])[0].worked


class Ready(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # The name comes from the library.
        self.send_response(200 if self.path == "/ready" else 503)
        self.end_headers()


def test_a_server_is_waited_for(shell: Shell, capsys: pytest.CaptureFixture[str]) -> None:
    server = HTTPServer(("127.0.0.1", 0), Ready)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://127.0.0.1:{server.server_port}"
    try:
        start_server(shell, "sleep 0.1", f"{address}/ready", seconds=5)
        with pytest.raises(JourneyError, match="nothing answered"):
            start_server(shell, "echo the reason", f"{address}/busy", seconds=1)
    finally:
        server.shutdown()
        server.server_close()
    assert "the reason" in capsys.readouterr().out


def test_the_commit_takes_the_place_of_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, address = tmp_path / "source", "https://example.invalid/project.git"

    def git(folder: Path, *arguments: str) -> str:
        identity = ("-c", "user.name=a", "-c", "user.email=a@example.invalid")
        return subprocess.run(
            ["git", *identity, *arguments], cwd=folder, check=True, capture_output=True, text=True
        ).stdout.strip()

    source.mkdir()
    git(source, "init", "--quiet", "--initial-branch", "main")
    git(source, "commit", "--quiet", "--allow-empty", "--message", "on main")
    git(source, "checkout", "--quiet", "-b", "topic")
    git(source, "commit", "--quiet", "--allow-empty", "--message", "on the branch")
    monkeypatch.setattr(journey, "ROOT", source)
    for name, value in serve_commit(tmp_path, address).items():
        monkeypatch.setenv(name, value)
    git(tmp_path, "clone", "--quiet", address, "clone")
    clone = tmp_path / "clone"
    git(clone, "fetch", "--quiet")
    assert git(clone, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert git(clone, "rev-parse", "origin/main") == git(source, "rev-parse", "topic")


def test_the_table_has_each_step() -> None:
    steps = [Step("sed a | ask\nmore", 1.6, "Worked"), Step("b", 0, "**Failed**, why", False)]
    assert table_of(steps).splitlines()[2:] == [
        "| `sed a \\| ask` | 2 | Worked |",
        "| `b` | 0 | **Failed**, why |",
    ]


def test_it_refuses_to_run_outside_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(journey, "read_journey", lambda _: pytest.fail("It went on"))
    assert journey.main() == 1
