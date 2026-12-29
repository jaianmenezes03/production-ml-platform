"""What `tools/exercise.py` decides without Docker. The real failure is in `tests/stack`."""

import json
import signal
import socket
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

import cluster
import exercise
import exercise_features
import exercise_service
from fraud_platform.features.history import CardHistory
from fraud_platform.features.online_store import OnlineStoreError, StoredHistory

LEFT = f"fraud-exercise-{'a' * 32}"
SHARED = ["fraud-platform", "fraud", "", "fraud-exercise-", f"{LEFT}a", f"x{LEFT}", LEFT.upper()]
GOOD = "\n".join(
    f"## {title}\n\n1. `docker compose ps {number}` shows it\n- Look at it\n"
    for number, title in enumerate(exercise.SECTIONS)
)


class Docker:
    """Answers the commands. `down` is the only one that brings a project to its end."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.projects = {"fraud-platform", ""}
        self.redis = True
        self.breaks: dict[str, Callable[[], object]] = {}

    def __call__(self, *command: str, **_: object) -> str:
        self.calls.append(command)
        if command[0] == "git":
            return "c" * 40 if command[1] == "rev-parse" else ""
        if command[1] != "compose":
            return "\n".join(sorted(self.projects))
        assert command[2] == "--project-name"
        assert [Path(path).name for path in command[5:8:2]] == [
            "compose.yaml",
            "exercise-ports.yaml",
        ]
        name, action = command[3], command[8]
        assert name.startswith("fraud-exercise-")
        self.projects.add(name)
        if action in self.breaks:
            self.breaks[action]()
        if action == "down":
            assert "--volumes" in command
            self.projects.remove(name)
        self.redis = action == "start" or (self.redis and action != "kill")
        return "Exited (137)" if action == "ps" else f"answer of {action}"

    def actions(self) -> list[str]:
        return [command[8] for command in self.calls if command[1] == "compose"]


@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> Docker:
    fake = Docker()
    kept: list[StoredHistory] = []

    class Store:
        def __enter__(self) -> "Store":
            return self

        def __exit__(self, *_: object) -> None:
            pass

        def save(self, previous: StoredHistory, history: CardHistory) -> StoredHistory:
            kept.append(StoredHistory(history, previous.version + 1))
            return kept[0]

        def read(self, card: int) -> StoredHistory:
            if not fake.redis:
                raise OnlineStoreError("The store could not be reached")
            return kept[0]

    monkeypatch.setattr(cluster, "run", fake)
    monkeypatch.setattr(exercise, "store_of", lambda _: Store())
    monkeypatch.setattr(exercise, "PAUSE", 0)
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        # Not the real one, which an exercise of this machine could have.
        monkeypatch.setattr(exercise, "LOCK_PORT", free.getsockname()[1])
    return fake


@pytest.fixture
def sigterm() -> Iterator[None]:
    before = signal.getsignal(signal.SIGTERM)
    yield
    signal.signal(signal.SIGTERM, before)


def record_in(folder: Path) -> dict[str, Any]:
    (path,) = folder.iterdir()
    record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return record


def test_every_runbook_has_an_exercise_and_the_right_format() -> None:
    names = {path.stem for path in exercise.RUNBOOKS.glob("*.md")} - {"README"}
    of_service = {one.runbook for one in exercise_service.EXERCISES.values()}
    assert names == set(exercise.EXERCISES) | of_service | set(exercise_features.EXERCISES)
    for name in names:
        exercise.read_runbook(exercise.RUNBOOKS / f"{name}.md")


def test_only_the_commands_of_three_sections_are_run(tmp_path: Path) -> None:
    path = tmp_path / "one.md"
    path.write_text(GOOD, encoding="utf-8")
    assert exercise.read_runbook(path) == exercise.Runbook(
        confirm=(("docker", "compose", "ps", "1"),),
        steps=(("docker", "compose", "ps", "3"),),
        ended=(("docker", "compose", "ps", "4"),),
    )


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("## Symptom", "## Signs", "sections must be"),
        ("## Symptom\n\n1. `docker compose ps 0` shows it\n- Look at it\n", "", "sections must be"),
        ("\n1. `docker compose ps 0` shows it\n- Look at it\n", "", "'Symptom' is empty"),
        ("1. `docker compose ps 3` shows it\n", "", "'Steps' has no command"),
        ("docker compose ps 1", "docker compose -p fraud-platform ps", "is not 'docker compose"),
        ("docker compose ps 3", "docker compose", "is not 'docker compose"),
        ("docker compose ps 3", "docker stop fraud-platform-redis-1", "is not 'docker compose"),
        ("docker compose ps 4", "kubectl delete namespace fraud", "is not 'docker compose"),
        *(
            ("docker compose ps 3", f"uv run python -m fraud_platform.{rest}", "is not 'docker c")
            for rest in (
                "training.promotion",
                "streaming.parity --settings configs/streaming.yaml",
                "streaming.parity --topic transactions-a --splits data",
                "streaming.parity --topic",
                "streaming.parity --topic other",
            )
        ),
    ],
)
def test_a_runbook_out_of_format_is_refused(
    tmp_path: Path, old: str, new: str, problem: str
) -> None:
    assert GOOD.count(old) == 1
    path = tmp_path / "one.md"
    path.write_text(GOOD.replace(old, new), encoding="utf-8")
    with pytest.raises(exercise.ExerciseError, match=problem):
        exercise.read_runbook(path)


@pytest.mark.parametrize("name", SHARED)
def test_a_place_that_no_exercise_made_is_refused(docker: Docker, name: str) -> None:
    with pytest.raises(exercise.ExerciseError, match="was not made by an exercise"):
        exercise.Stack(name)
    with (
        pytest.raises(exercise.ExerciseError, match="was not made by an exercise"),
        exercise.own_namespace(name),
    ):
        pytest.fail("It used a namespace that is not its own")
    assert docker.calls == []


def test_the_runbook_is_followed_and_the_times_are_recorded(docker: Docker, tmp_path: Path) -> None:
    docker.projects.add(LEFT)
    start = datetime.now(UTC) - timedelta(seconds=1)
    path = exercise.run_exercise("store-down", tmp_path)
    assert docker.projects == {"fraud-platform", ""}
    order = ["down", "up", "kill", "ps", "logs", "start", "exec", "down"]
    assert docker.actions() == order
    record = json.loads(path.read_text(encoding="utf-8"))
    times = record.pop("times")
    assert record == {
        "format": 1,
        "exercise": "store-down",
        "commit": "c" * 40,
        "uncommitted_changes": False,
        "cause_was_known": True,
        "finished": True,
        "problem": None,
    }
    assert list(times) == ["failure", "detection", "recovery"]
    seconds = [event["seconds_after_failure"] for event in times.values()]
    assert seconds[0] == 0
    assert seconds == sorted(seconds)
    moments = [datetime.fromisoformat(event["at"]) for event in times.values()]
    assert start < moments[0] <= moments[1] <= moments[2] <= datetime.now(UTC)


@pytest.mark.parametrize("action", ["up", "kill", "ps", "logs", "start", "exec", "down"])
def test_an_exercise_that_breaks_is_removed_and_says_that_it_did_not_finish(
    docker: Docker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    def fail() -> None:
        raise cluster.ClusterError(f"{action} broke")

    docker.breaks[action] = fail
    monkeypatch.setattr(sys, "argv", ["exercise.py", "store-down", "--records", str(tmp_path)])
    assert exercise.main() == 1
    record = record_in(tmp_path)
    assert not record["finished"]
    assert record["problem"] == f"{action} broke"
    assert docker.actions()[-1] == "down"
    # Only a `down` that fails leaves something, and the next exercise removes it.
    assert len(docker.projects) == (3 if action == "down" else 2)


@pytest.mark.parametrize("number", [signal.SIGINT, signal.SIGTERM])
def test_an_exercise_that_is_stopped_is_removed(
    docker: Docker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    sigterm: None,
    number: signal.Signals,
) -> None:
    docker.breaks["logs"] = lambda: signal.raise_signal(number)
    monkeypatch.setattr(sys, "argv", ["exercise.py", "store-down", "--records", str(tmp_path)])
    with pytest.raises((KeyboardInterrupt, SystemExit)):
        exercise.main()
    assert docker.projects == {"fraud-platform", ""}
    record = record_in(tmp_path)
    assert not record["finished"]
    assert record["problem"]
    assert list(record["times"]) == ["failure", "detection"]


def test_a_killed_exercise_already_said_that_it_did_not_finish(
    docker: Docker, tmp_path: Path
) -> None:
    exercise.Record(tmp_path, "store-down").mark("failure")
    record = record_in(tmp_path)
    assert not record["finished"]
    assert record["problem"] == "It was stopped before the end"
    assert list(record["times"]) == ["failure"]


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"fail": lambda _: None}, "did not notice the failure"),
        ({"cause": "Paused"}, "did not show 'Paused'"),
        ({"prepare": lambda _: lambda: False}, "errors before the failure"),
    ],
)
def test_an_exercise_that_proves_nothing_is_an_error(
    docker: Docker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[str, Any],
    problem: str,
) -> None:
    good = vars(exercise.EXERCISES["store-down"])
    monkeypatch.setitem(exercise.EXERCISES, "store-down", exercise.Exercise(**good | changes))
    monkeypatch.setattr(exercise, "NOTICE_SECONDS", 0.05)
    with pytest.raises(exercise.ExerciseError, match=problem):
        exercise.run_exercise("store-down", tmp_path)
    assert docker.projects == {"fraud-platform", ""}


def test_steps_that_do_not_help_are_an_error(
    docker: Docker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runbook = exercise.read_runbook(exercise.RUNBOOKS / "store-down.md")
    useless = exercise.Runbook(runbook.confirm, runbook.confirm, runbook.ended)
    monkeypatch.setattr(exercise, "read_runbook", lambda _: useless)
    monkeypatch.setattr(exercise, "RECOVERY_SECONDS", 0.05)
    with pytest.raises(exercise.ExerciseError, match="did not bring the answers back"):
        exercise.run_exercise("store-down", tmp_path)
    assert "recovery" not in record_in(tmp_path)["times"]


def test_a_store_that_comes_back_empty_did_not_recover(
    docker: Docker, monkeypatch: pytest.MonkeyPatch
) -> None:
    answers = exercise.keep_a_history(exercise.Stack(LEFT))
    assert answers()
    store = exercise.store_of(exercise.Stack(LEFT))
    empty = StoredHistory(CardHistory(1), version=0)
    monkeypatch.setattr(type(store), "read", lambda *_: empty)
    with pytest.raises(exercise.ExerciseError, match="lost a history"):
        answers()


def test_there_is_only_one_exercise_at_a_time(docker: Docker, tmp_path: Path) -> None:
    with (
        exercise.one_at_a_time(),
        pytest.raises(exercise.ExerciseError, match="Another exercise is running"),
    ):
        exercise.run_exercise("store-down", tmp_path)
    # It may be the other one that is running, so nothing of it is touched.
    assert docker.calls == []


def test_a_stop_during_the_removal_does_not_leave_it_halfway(
    docker: Docker, tmp_path: Path, sigterm: None
) -> None:
    signal.signal(signal.SIGTERM, exercise.stop)

    def stop_twice() -> None:
        signal.raise_signal(signal.SIGTERM)
        signal.raise_signal(signal.SIGINT)

    docker.breaks["down"] = stop_twice
    exercise.run_exercise("store-down", tmp_path)
    assert docker.projects == {"fraud-platform", ""}
    assert signal.getsignal(signal.SIGTERM) is exercise.stop


def test_a_failure_that_was_not_caused_has_no_time(docker: Docker, tmp_path: Path) -> None:
    def refuse() -> None:
        raise cluster.ClusterError("kill broke")

    docker.breaks["kill"] = refuse
    with pytest.raises(cluster.ClusterError, match="kill broke"):
        exercise.run_exercise("store-down", tmp_path)
    assert record_in(tmp_path)["times"] == {}


@pytest.mark.parametrize("item", ["  1. ", "- ", "\t* ", "+ ", "2) "])
def test_no_command_is_skipped_for_how_its_item_is_written(tmp_path: Path, item: str) -> None:
    path = tmp_path / "one.md"
    extra = f"3` shows it\n{item}`docker compose logs` shows more"
    path.write_text(GOOD.replace("3` shows it", extra), encoding="utf-8")
    assert exercise.read_runbook(path).steps == (
        ("docker", "compose", "ps", "3"),
        ("docker", "compose", "logs"),
    )


class Kubectl:
    def __init__(self) -> None:
        self.names = {"fraud", "default", LEFT}
        self.stopped = False

    def __call__(self, action: str, _: str, *more: str) -> str:
        if action == "get":
            return "\n".join(f"namespace/{name}" for name in sorted(self.names))
        if action == "delete":
            self.names.remove(more[0])
            return ""
        self.names.add(more[0])
        if self.stopped:
            raise KeyboardInterrupt
        return ""


def use_namespace(names: list[str]) -> None:
    with exercise.own_namespace() as name:
        names.append(name)
        raise RuntimeError("halfway")


@pytest.mark.parametrize("stopped", [False, True])
def test_a_namespace_is_deleted_also_when_its_creation_was_stopped(
    monkeypatch: pytest.MonkeyPatch, stopped: bool
) -> None:
    kubectl = Kubectl()
    kubectl.stopped = stopped
    monkeypatch.setattr(cluster, "kubectl", kubectl)
    names: list[str] = []
    with pytest.raises(KeyboardInterrupt if stopped else RuntimeError):
        use_namespace(names)
    assert len(names) == (0 if stopped else 1)
    # Also the one that a killed exercise left.
    assert kubectl.names == {"fraud", "default"}
