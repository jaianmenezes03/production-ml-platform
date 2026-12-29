"""Causes an incident in a private place, follows its runbook as written, and records the times.

See docs/runbooks/README.md. The shared stack and the main namespace are never touched.
"""

import argparse
import json
import re
import shlex
import signal
import socket
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

import cluster
from check_docs import section
from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.online_store import OnlineStore, OnlineStoreError, StoredHistory

RUNBOOKS = cluster.ROOT / "docs" / "runbooks"
RECORDS = cluster.ROOT / "artifacts" / "exercises"
COMPOSE_FILES = (cluster.ROOT / "compose.yaml", Path(__file__).with_name("exercise-ports.yaml"))
FORMAT = 1
CONFIRM, STEPS, ENDED = "How to confirm", "Steps", "How to know that it ended"
SECTIONS = ["Symptom", CONFIRM, "Effect on the answers", STEPS, ENDED, "What never to do"]
# An item that starts with a command is run. The others are for the person who reads.
COMMAND = re.compile(r"^[ \t]*(?:\d+[.)]|[-*+])[ \t]+`([^`]+)`", re.M)
OWN_NAME = re.compile(r"fraud-exercise-[0-9a-f]{32}")
# Nothing answers here. An exercise holds the port, because two at once would change the times.
LOCK_PORT = 5003
START_SECONDS = 180
NOTICE_SECONDS = 60
RECOVERY_SECONDS = 120
PAUSE = 0.2

Command = tuple[str, ...]
# Asks as a client does. False is the symptom.
Answers = Callable[[], bool]


class ExerciseError(RuntimeError):
    """The exercise did not finish, and the text says why."""


@dataclass(frozen=True)
class Runbook:
    confirm: tuple[Command, ...]
    steps: tuple[Command, ...]
    ended: tuple[Command, ...]


def read_runbook(path: Path) -> Runbook:
    text = path.read_text(encoding="utf-8")
    if re.findall(r"^## (.+)$", text, re.M) != SECTIONS:
        raise ExerciseError(f"{path.name}: the sections must be {', '.join(SECTIONS)}")
    for title in SECTIONS:
        if not section(text, title):
            raise ExerciseError(f"{path.name}: '{title}' is empty")
    return Runbook(*(commands_of(path, text, title) for title in (CONFIRM, STEPS, ENDED)))


def commands_of(path: Path, text: str, title: str) -> tuple[Command, ...]:
    commands = tuple(tuple(shlex.split(found)) for found in COMMAND.findall(section(text, title)))
    if not commands:
        raise ExerciseError(f"{path.name}: '{title}' has no command")
    for command in commands:
        # An option before the action, such as `-p`, could choose the shared stack.
        if command[:2] != ("docker", "compose") or not re.match(r"[a-z]", "".join(command[2:3])):
            raise ExerciseError(f"{path.name}: '{shlex.join(command)}' is not 'docker compose ...'")
    return commands


def require_own(name: str) -> str:
    """The shared stack is `fraud-platform` and the main namespace is `fraud`."""
    if not OWN_NAME.fullmatch(name):
        raise ExerciseError(f"'{name}' was not made by an exercise, so nothing is done there")
    return name


def new_name() -> str:
    return f"fraud-exercise-{uuid.uuid4().hex}"


class Stack:
    """A copy of Redis and Feast with its own containers, network, volumes and ports."""

    def __init__(self, name: str) -> None:
        self.name = require_own(name)

    def compose(self, *arguments: str) -> str:
        files = [argument for path in COMPOSE_FILES for argument in ("--file", str(path))]
        # The options win over the variables of the shell, which could name another project.
        command = ("docker", "compose", "--project-name", self.name, *files, *arguments)
        # A child that outlives a killed exercise keeps the next one waiting.
        return cluster.run(*command, seconds=START_SECONDS, keeps_lock=True)

    def follow(self, commands: tuple[Command, ...]) -> str:
        return "\n".join(self.compose(*command[2:]) for command in commands)

    def remove(self) -> None:
        self.compose("down", "--volumes", "--timeout", "2")


@contextmanager
def uninterrupted() -> Iterator[None]:
    """A second Ctrl+C, or one that comes at the end, would leave the place half removed."""
    before = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
    try:
        for number in before:
            signal.signal(number, signal.SIG_IGN)
        yield
    finally:
        for number, handler in before.items():
            signal.signal(number, handler)


@contextmanager
def private_stack() -> Iterator[Stack]:
    stack = Stack(new_name())
    try:
        stack.compose("up", "--build", "--wait", "--wait-timeout", "120", "redis", "feast")
        yield stack
    finally:
        with uninterrupted():
            stack.remove()


def remove_old_stacks() -> None:
    """What an exercise that was killed left. Only with the lock, or one could be running."""
    label = ("--format", '{{.Label "com.docker.compose.project"}}')
    found: set[str] = set()
    for command in (("ps", "--all"), ("volume", "ls"), ("network", "ls")):
        found.update(cluster.run("docker", *command, *label).splitlines())
    for name in sorted(filter(OWN_NAME.fullmatch, found)):
        Stack(name).remove()


@contextmanager
def own_namespace(name: str | None = None) -> Iterator[str]:
    """Only with the lock, because it first deletes what an exercise that was killed left."""
    name = require_own(new_name() if name is None else name)
    for line in cluster.kubectl("get", "namespaces", "--output", "name").splitlines():
        old = line.removeprefix("namespace/")
        if OWN_NAME.fullmatch(old):
            cluster.kubectl("delete", "namespace", old)
    try:
        # It can be created even if the command is stopped before it answers.
        cluster.kubectl("create", "namespace", name)
        yield name
    finally:
        with uninterrupted():
            cluster.kubectl("delete", "namespace", name, "--ignore-not-found")


@contextmanager
def one_at_a_time() -> Iterator[None]:
    with socket.socket() as lock:
        if sys.platform == "win32":
            lock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            lock.bind(("127.0.0.1", LOCK_PORT))
        except OSError:
            raise ExerciseError(
                f"Another exercise is running, or something else uses the port {LOCK_PORT}"
            ) from None
        lock.set_inheritable(True)
        yield


@dataclass(frozen=True)
class Moment:
    """The clock of the machine can be corrected in the middle, so it does not measure."""

    at: datetime
    seconds: float

    @classmethod
    def now(cls) -> "Moment":
        return cls(datetime.now(UTC), time.monotonic())


class Record:
    """Written at each event, so that an exercise that is killed says that it did not finish."""

    def __init__(self, folder: Path, exercise: str) -> None:
        self.path = folder / f"{exercise}-{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}.json"
        self._failed_at = 0.0
        self._data: dict[str, Any] = {
            "format": FORMAT,
            "exercise": exercise,
            "commit": cluster.run("git", "rev-parse", "HEAD"),
            "uncommitted_changes": bool(cluster.run("git", "status", "--porcelain")),
            # The one who follows the runbook here is the one who caused the failure.
            "cause_was_known": True,
            "finished": False,
            "problem": "It was stopped before the end",
            "times": {},
        }
        folder.mkdir(parents=True, exist_ok=True)
        self._save()

    def mark(self, event: str, moment: "Moment | None" = None) -> None:
        moment = moment or Moment.now()
        if event == "failure":
            self._failed_at = moment.seconds
        self._data["times"][event] = {
            "at": moment.at.isoformat(timespec="milliseconds"),
            "seconds_after_failure": round(moment.seconds - self._failed_at, 3),
        }
        self._save()

    def end(self, problem: str | None) -> None:
        self._data |= {"finished": problem is None, "problem": problem}
        self._save()

    def _save(self) -> None:
        new = self.path.with_suffix(".new")
        new.write_text(json.dumps(self._data, indent=2) + "\n", encoding="utf-8")
        new.replace(self.path)


@dataclass(frozen=True)
class Exercise:
    """`cause` is what the commands of "How to confirm" have to show."""

    prepare: Callable[[Stack], Answers]
    fail: Callable[[Stack], object]
    cause: str


def keep_a_history(stack: Stack) -> Answers:
    """The client reads a made-up card, and a history that is not the one it had is a loss."""
    card = 1
    history = CardHistory(card).add(CardTransaction("made-up", card, datetime(2020, 6, 1), 1.5))
    with store_of(stack) as store:
        kept = store.save(StoredHistory(CardHistory(card), version=0), history)

    def answers() -> bool:
        try:
            with store_of(stack) as store:
                found = store.read(card)
        except (OnlineStoreError, cluster.ClusterError):
            return False
        if found != kept:
            raise ExerciseError("The store answers, but it lost a history")
        return True

    return answers


def store_of(stack: Stack) -> OnlineStore:
    # Docker can give another port to a container that starts again.
    return OnlineStore(f"http://{stack.compose('port', 'feast', '6566')}", seconds=3)


# Each one has a runbook with the same name.
EXERCISES = {
    "store-down": Exercise(keep_a_history, lambda stack: stack.compose("kill", "redis"), "Exited"),
}


def wait_until(answers: Answers, expected: bool, seconds: float, problem: str) -> None:
    limit = time.monotonic() + seconds
    while answers() is not expected:
        if time.monotonic() > limit:
            raise ExerciseError(f"{problem} in {seconds:g} seconds")
        time.sleep(PAUSE)


def carry_out(exercise: Exercise, runbook: Runbook, record: Record) -> None:
    with private_stack() as stack:
        answers = exercise.prepare(stack)
        if not answers():
            raise ExerciseError("The client had errors before the failure")
        # From before the command, so that no time looks shorter than it was.
        start = Moment.now()
        exercise.fail(stack)
        record.mark("failure", start)
        wait_until(answers, False, NOTICE_SECONDS, "The client did not notice the failure")
        record.mark("detection")
        if exercise.cause not in stack.follow(runbook.confirm):
            raise ExerciseError(f"'{CONFIRM}' did not show '{exercise.cause}'")
        stack.follow(runbook.steps)
        wait_until(answers, True, RECOVERY_SECONDS, "The steps did not bring the answers back")
        record.mark("recovery")
        stack.follow(runbook.ended)


def run_exercise(name: str, folder: Path) -> Path:
    """Gives back the record. It says that the exercise finished only after the copy is gone."""
    runbook = read_runbook(RUNBOOKS / f"{name}.md")
    with one_at_a_time():
        remove_old_stacks()
        record = Record(folder, name)
        try:
            carry_out(EXERCISES[name], runbook, record)
        except BaseException as error:
            record.end(str(error) or type(error).__name__)
            raise
        record.end(None)
    return record.path


def stop(*_: object) -> NoReturn:
    raise SystemExit("The exercise was stopped")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=sorted(EXERCISES))
    parser.add_argument("--records", type=Path, default=RECORDS, help="The folder of the record")
    arguments = parser.parse_args()
    # Without this the process would end at once and leave the copy running.
    signal.signal(signal.SIGTERM, stop)
    try:
        path = run_exercise(arguments.name, arguments.records)
    except (ExerciseError, cluster.ClusterError, OnlineStoreError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"{path.read_text(encoding='utf-8')}{path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
