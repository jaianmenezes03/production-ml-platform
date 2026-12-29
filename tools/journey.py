"""Follows docs/journey.md in a new clone, with the commands of the page and not a copy of them.

Only the workflow `journey` runs it, because the page stops the stack and deletes the cluster. The
commit under test takes the place of `main` in GitHub, so a branch can be followed too.
"""

import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).parents[1]
PAGE = "docs/journey.md"
INSPECTING = "docs/inspecting-experiments.md"

# What this machine cannot do. Their `--help` still runs, so that a renamed one is noticed.
SKIPPED = {
    "uv run poe data": "the rows are made up and not downloaded",
    "uv run python -m fraud_platform.training.compare": "a training on made-up rows cannot agree",
    "uv run python tools/benchmark_model.py": "it needs a quiet machine and the real rows",
    "uv run python tools/compare_benchmark.py": "there is no benchmark to compare",
}
INSTEAD = {"uv run poe data": "uv run python tools/made_up_dataset.py"}
# They run until the end, and answer here when they are ready.
SERVERS = {
    "uv run mlflow server": "http://127.0.0.1:5000/health",
    "uv run python -m fraud_platform.serving": "http://127.0.0.1:8000/readyz",
}
SERVER_SECONDS = 120
# What the page says about the end of a command, apart from the answers of the API.
SAYS = {
    "uv run python -m fraud_platform.streaming.histories": "983 histories loaded",
    "uv run poe release": "\nRunning ",
}
BLOCKED = "uv run python -m fraud_platform.training.promotion <run id of logistic_regression>"
BLOCKED_BY = 3

BLOCK = re.compile(r"^```bash\n(.*?)^```$", re.M | re.S)
HEREDOC = re.compile(r"<<'?(\w+)'?")
ANSWER = re.compile(r"^\| [^|]+ \| (\d{3}) \| (.+) \|$", re.M)
PLACEHOLDER = re.compile(r"<([a-z][a-z_ ]*)>")
TRAINED = re.compile(r"^(\w+): validation PR-AUC .* run ([0-9a-f]{32})$", re.M)
# As `registry.champion` prints them.
PRINTED = {
    "version": re.compile(r"^version: \S+ (\d+)$", re.M),
    "digest": re.compile(r"^digest: ([0-9a-f]{64})$", re.M),
    "run id": re.compile(r"^run: ([0-9a-f]{32})$", re.M),
    "attempt id": re.compile(r"^approved by attempt: ([0-9a-f]{32})$", re.M),
}


class JourneyError(RuntimeError):
    """The page cannot be followed, and the text says where."""


@dataclass(frozen=True)
class Outcome:
    status: int
    output: str


@dataclass(frozen=True)
class Step:
    command: str
    seconds: float
    result: str
    worked: bool = True


def part(page: str, title: str) -> str:
    """From one title to the next one of the same level."""
    found = re.search(rf"^## {re.escape(title)}\n(.*?)(?=^## |\Z)", page, re.M | re.S)
    if found is None:
        raise JourneyError(f"There is no part called {title}")
    return found.group(1)


def split_commands(block: str) -> list[str]:
    """A command goes on after a backslash, and until the end of the text that it writes."""
    commands: list[str] = []
    lines: list[str] = []
    end = None
    for line in block.splitlines():
        lines.append(line)
        if end is None and (heredoc := HEREDOC.search(line)):
            end = heredoc.group(1)
        elif line == end:
            end = None
        if end is None and not line.endswith("\\") and line.strip():
            commands.append("\n".join(lines))
            lines = []
    if any(line.strip() for line in lines):
        raise JourneyError(f"A command does not end: {lines[0]}")
    return commands


def commands_of(text: str) -> list[str]:
    return [command for block in BLOCK.findall(text) for command in split_commands(block)]


def inspecting_commands(page: str) -> list[str]:
    """This page has them inside the text, after the address of the server."""
    text = part(page, "In your own MLflow")
    address = re.search(r"such as `(http://[^`]+)`", text)
    commands = re.findall(r"`(uv run [^`]+)`", text)
    if address is None or not commands:
        raise JourneyError(f"{INSPECTING} has no address or no command")
    return [f"export MLFLOW_TRACKING_URI={address.group(1)}", *commands]


def read_journey(root: Path) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """Every command in order, and the status and words of each answer of the API."""
    page = (root / PAGE).read_text(encoding="utf-8")
    calls = part(page, "3. Call the API")
    commands = [
        *commands_of(part(page, "1. Run the platform")),
        *inspecting_commands((root / INSPECTING).read_text(encoding="utf-8")),
        *commands_of(calls),
        *commands_of(part(page, "4. Repeat the benchmark")),
    ]
    answers = [(status, re.findall(r"`(\w+)`", text)) for status, text in ANSWER.findall(calls)]
    require_rules(commands, answers)
    return commands, answers


def is_call(command: str) -> bool:
    return re.search(r"(?:^|\| )ask\b(?!\()", command) is not None


def rule_of(command: str, rules: Mapping[str, str]) -> str | None:
    return next((key for key in rules if f"{command} ".startswith(f"{key} ")), None)


def require_rules(commands: Sequence[str], answers: Sequence[tuple[str, list[str]]]) -> None:
    """A rule that finds nothing would stop checking in silence after a change of the page."""
    for rule in (*SKIPPED, *SERVERS, *SAYS, BLOCKED):
        found = sum(rule_of(command, {rule: ""}) is not None for command in commands)
        if found != 1:
            raise JourneyError(f"The page has {found} commands like this one, and not 1: {rule}")
    calls = sum(map(is_call, commands))
    if not calls or calls != len(answers):
        raise JourneyError(f"The page has {calls} requests and {len(answers)} answers")
    if not all(words for _, words in answers):
        raise JourneyError("An answer in the table says nothing that can be compared")


def values_in(output: str) -> dict[str, str]:
    """What a reader copies from a command to the next ones."""
    printed = {name: found.group(1) for name, p in PRINTED.items() if (found := p.search(output))}
    return {**printed, **{f"run id of {name}": run for name, run in TRAINED.findall(output)}}


def fill(command: str, values: Mapping[str, str]) -> str:
    def value(match: re.Match[str]) -> str:
        if match.group(1) not in values:
            raise JourneyError(f"no command printed the {match.group(1)}")
        return values[match.group(1)]

    return PLACEHOLDER.sub(value, command)


def problem_of(command: str, outcome: Outcome, answer: tuple[str, list[str]] | None) -> str | None:
    """`command` is as the page has it."""
    if command == BLOCKED:
        gates = len(re.findall(r"^BLOCK ", outcome.output, re.M))
        if outcome.status == 1 and gates == BLOCKED_BY:
            return None
        return f"it ended with {outcome.status} and {gates} gates blocked it"
    if outcome.status:
        return f"it ended with {outcome.status}"
    rule = rule_of(command, SAYS)
    if rule and SAYS[rule] not in f"\n{outcome.output}":
        return f"it did not say {SAYS[rule].strip()}"
    if answer:
        status, words = answer
        body, _, found = outcome.output.strip().rpartition("\n")
        if found != status:
            return f"the status is {found} and not {status}"
        missing = [word for word in words if f'"{word}"' not in body]
        if missing:
            return f"the answer does not have {', '.join(missing)}"
    return None


class Shell:
    """One Bash for the whole page, because it keeps the folder, the variables and `ask`."""

    def __init__(self, program: str, folder: Path, environment: Mapping[str, str]) -> None:
        self._folder = folder
        self._process = subprocess.Popen(
            [program, "--noprofile", "--norc"],
            cwd=folder,
            env=dict(environment),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            # So that the servers can be stopped with it.
            start_new_session=True,
        )
        self._send("set -o pipefail")

    def run(self, command: str) -> Outcome:
        return self._send(f"source '{self._write(command)}' < /dev/null")

    def start(self, command: str) -> Path:
        """Gives back its log."""
        log = self._folder / f"server-{uuid.uuid4().hex}.log"
        self._send(f"source '{self._write(command)}' < /dev/null > '{log.as_posix()}' 2>&1 &")
        return log

    def close(self) -> None:
        if sys.platform == "win32":
            self._process.kill()
        else:
            os.killpg(self._process.pid, signal.SIGTERM)
        self._process.communicate()

    def _write(self, command: str) -> str:
        # A file, because a program could read what comes next in the input of the shell.
        path = self._folder / f"command-{uuid.uuid4().hex}.sh"
        path.write_text(f"{command}\n", encoding="utf-8", newline="\n")
        return path.as_posix()

    def _send(self, line: str) -> Outcome:
        if self._process.stdin is None or self._process.stdout is None:
            raise JourneyError("The shell has no input or output")
        mark = uuid.uuid4().hex
        self._process.stdin.write(f"{line}\nprintf '\\n%s %d\\n' {mark} \"$?\"\n")
        self._process.stdin.flush()
        lines: list[str] = []
        for text in self._process.stdout:
            if text.startswith(f"{mark} "):
                # Without the line break that `printf` puts before the mark.
                return Outcome(int(text.split()[1]), "".join(lines)[:-1])
            lines.append(text)
            sys.stdout.write(text)
            sys.stdout.flush()
        raise JourneyError("The shell ended before the command did")


def start_server(shell: Shell, command: str, address: str, seconds: int = SERVER_SECONDS) -> None:
    log = shell.start(command)
    tries = f"--retry {seconds} --retry-delay 1 --retry-max-time {seconds} --retry-all-errors"
    if shell.run(f"curl -fsS --max-time 5 {tries} {address} 2> /dev/null").status:
        sys.stdout.write(log.read_text(encoding="utf-8", errors="replace")[-3000:])
        raise JourneyError(f"nothing answered at {address} in {seconds} seconds")


def follow_one(
    shell: Shell, command: str, values: dict[str, str], answer: tuple[str, list[str]] | None
) -> str:
    """Gives back the result for the table. The values that it prints are added to `values`."""
    if rule := rule_of(command, SKIPPED):
        for text in (f"{fill(command, values)} --help", INSTEAD.get(rule)):
            if text and (status := shell.run(text).status):
                raise JourneyError(f"it ended with {status}, for: {text}")
        return f"Only its help, because {SKIPPED[rule]}"
    filled = fill(command, values)
    if rule := rule_of(command, SERVERS):
        start_server(shell, filled, SERVERS[rule])
        return "Ready"
    outcome = shell.run(filled)
    if problem := problem_of(command, outcome, answer):
        raise JourneyError(problem)
    values.update(values_in(outcome.output))
    return "Blocked, as expected" if command == BLOCKED else "Worked"


def follow(
    shell: Shell, commands: Sequence[str], answers: Sequence[tuple[str, list[str]]]
) -> list[Step]:
    """Stops at the first problem, as a reader would. That step is the last one."""
    steps: list[Step] = []
    values: dict[str, str] = {}
    waiting = iter(answers)
    for command in commands:
        sys.stdout.write(f"::group::{command.splitlines()[0]}\n")
        start = time.monotonic()
        worked = True
        try:
            result = follow_one(shell, command, values, next(waiting) if is_call(command) else None)
        except JourneyError as error:
            result, worked = f"**Failed**, {error}", False
        sys.stdout.write("::endgroup::\n")
        steps.append(Step(command, time.monotonic() - start, result, worked))
        if not worked:
            sys.stdout.write(f"::error::{command.splitlines()[0]}: {result}\n")
            break
    return steps


def table_of(steps: Sequence[Step]) -> str:
    rows = []
    for step in steps:
        # A pipe would start another column.
        command = step.command.splitlines()[0].replace("|", "\\|")
        rows.append(f"| `{command}` | {step.seconds:.0f} | {step.result} |")
    return "\n".join(["| Step | Seconds | Result |", "| --- | ---: | --- |", *rows]) + "\n"


def serve_commit(folder: Path, address: str) -> dict[str, str]:
    """A copy of the repository with this commit as `main`, which git uses in place of GitHub."""
    origin = folder / "origin.git"
    commit = _git(ROOT, "rev-parse", "HEAD")
    _git(folder, "clone", "--quiet", "--bare", str(ROOT), str(origin))
    _git(origin, "update-ref", "refs/heads/main", commit)
    _git(origin, "symbolic-ref", "HEAD", "refs/heads/main")
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"url.{origin.as_uri()}.insteadOf",
        "GIT_CONFIG_VALUE_0": address,
    }


def _git(folder: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", *arguments], cwd=folder, capture_output=True, text=True, check=True
    ).stdout.strip()


def main() -> int:
    if os.environ.get("GITHUB_ACTIONS") != "true":
        sys.stderr.write("It stops the stack and deletes the cluster, so it only runs in CI\n")
        return 1
    commands, answers = read_journey(ROOT)
    [address] = re.findall(r"^git clone (\S+)$", "\n".join(commands), re.M)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name)
        environment = {**os.environ, **serve_commit(folder, address)}
        # The clone has its own.
        environment.pop("VIRTUAL_ENV", None)
        shell = Shell("bash", folder, environment)
        try:
            steps = follow(shell, commands, answers)
        finally:
            shell.close()
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as file:
            file.write(table_of(steps))
    sys.stdout.write(table_of(steps))
    return 0 if all(step.worked for step in steps) else 1


if __name__ == "__main__":
    sys.exit(main())
