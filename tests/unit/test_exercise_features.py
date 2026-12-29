"""What `tools/exercise_features.py` decides. The real failures are in `tests/stack`."""

import json
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

import cluster
import exercise
import exercise_features
from exercise import ExerciseError, Stack
from fraud_platform.features.history import CardHistory, CardTransaction
from fraud_platform.features.online_store import StoredHistory, final_histories
from fraud_platform.ingestion.splits import (
    TRAIN,
    VALIDATION,
    SplitFileError,
    manifest_checksums,
    read_split,
)
from fraud_platform.streaming.parity import load_settings
from fraud_platform.streaming.updater import UpdateError

OWN = f"fraud-exercise-{'a' * 32}"
SYMPTOMS = {
    "broker-down": "The broker at 127.0.0.1:19092 failed: timed out",
    "history-lost": "The store lost a history that was already saved",
}
REPLAY = "fraud_platform.streaming.parity"


class Place:
    """Docker, the programs and the updater. `broken` is what a test makes different."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.programs: list[tuple[str, ...]] = []
        self.settings: list[dict[str, Any]] = []
        self.version = 1
        self.failed = False
        self.symptom = ""
        self.deleted = "1"
        self.histories = "11"
        self.rebuilt = "12"
        self.wrong_step: str | None = exercise_features.NOT_EQUAL

    def run(self, *command: str, **_: object) -> str:
        if command[0] == "git":
            return ""
        if command[0] == sys.executable:
            return self.program(command[2:])
        assert command[:4] == ("docker", "compose", "--project-name", OWN)
        action = command[8:]
        if action[0] == "port":
            return "127.0.0.1:50001" if action[1] == "feast" else "127.0.0.1:50002"
        asked = [part for part in action if part in ("EVAL", "DBSIZE", "FLUSHALL")]
        self.calls.append((asked or action)[0])
        if action[0] == "kill" or "EVAL" in action:
            self.failed = True
            return self.deleted
        if "DBSIZE" in action:
            return self.histories
        if action[0] == "ps":
            return "Exited (137)" if "--all" in action else "Up 5 seconds (healthy)"
        return ""

    def program(self, command: tuple[str, ...]) -> str:
        self.programs.append(command)
        module, *options = command
        self.calls.append(module.rpartition(".")[2])
        if "--settings" in options:
            path = Path(options[options.index("--settings") + 1])
            load_settings(path)
            self.settings.append(yaml.safe_load(path.read_text(encoding="utf-8")))
        if module == REPLAY and self.failed and "FLUSHALL" not in self.calls:
            if self.symptom == SYMPTOMS["history-lost"] and self.wrong_step is not None:
                raise cluster.ClusterError(self.wrong_step)
        elif module == REPLAY:
            self.histories = self.rebuilt
        return ""


@pytest.fixture
def place(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Place:
    fake = Place()

    class Updater:
        def __init__(self, topic: str, *, broker: str, store: str) -> None:
            assert (topic, broker) == ("transactions-validation", "127.0.0.1:19092")
            assert store == "http://127.0.0.1:50001"

        def __enter__(self) -> "Updater":
            return self

        def __exit__(self, *_: object) -> None:
            fake.calls.append("closed")

        def update_next(self, _: float) -> bool:
            if fake.failed and fake.symptom:
                raise UpdateError(fake.symptom)
            fake.version += 1
            return True

    class Store:
        def __enter__(self) -> "Store":
            return self

        def __exit__(self, *_: object) -> None:
            pass

        def read(self, card: int) -> StoredHistory:
            row = CardTransaction("one", card, datetime(2020, 6, 1), 1.0)
            return StoredHistory(CardHistory(card).add(row), fake.version)

    @contextmanager
    def private(*services: str) -> Iterator[Stack]:
        assert services == ("redis", "redpanda", "feast")
        yield Stack(OWN)
        fake.calls.append("removed")

    monkeypatch.setattr(cluster, "run", fake.run)
    monkeypatch.setattr(exercise, "private_stack", private)
    monkeypatch.setattr(exercise, "store_of", lambda _: Store())
    monkeypatch.setattr(exercise, "remove_old_stacks", lambda: None)
    # Not the real one, which an exercise of this machine could have.
    monkeypatch.setattr(exercise, "LOCK_PORT", 0)
    monkeypatch.setattr(exercise_features, "Updater", Updater)
    return fake


def run(place: Place, name: str, folder: Path) -> dict[str, Any]:
    place.symptom = place.symptom or SYMPTOMS[name]
    path = exercise_features.run_exercise(name, folder)
    record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return record


def test_the_broker_comes_back_and_the_replay_goes_on(place: Place, tmp_path: Path) -> None:
    record = run(place, "broker-down", tmp_path)
    assert record["finished"]
    assert list(record["times"]) == ["failure", "detection", "recovery"]
    before = ["histories", "replay", "kill", "closed", "ps"]
    assert place.calls == [*before, "logs", "up", "parity", "ps", "removed"]
    # The same topic, because its confirmed events are still right.
    assert "--topic" not in place.programs[-1]


def test_a_lost_history_needs_an_empty_store_and_a_new_topic(place: Place, tmp_path: Path) -> None:
    record = run(place, "history-lost", tmp_path)
    assert record["finished"]
    times = record["times"]
    assert list(times) == ["failure", "detection", "wrong_step_noticed", "recovery"]
    before = ["histories", "replay", "EVAL", "closed", "DBSIZE"]
    steps = ["restart", "FLUSHALL", "up", "parity"]
    assert place.calls == [*before, "parity", *steps, "DBSIZE", "removed"]
    wrong, right = (command for command in place.programs if command[0] == REPLAY)
    assert "--topic" not in wrong
    assert right[right.index("--topic") + 1] == "transactions-validation-2"


def test_the_programs_never_get_the_shared_services_or_the_real_splits(
    place: Place, tmp_path: Path
) -> None:
    run(place, "history-lost", tmp_path)
    assert len(place.settings) == 3
    for settings in place.settings:
        assert settings["broker"] == "127.0.0.1:19092"
        assert settings["store"] == "http://127.0.0.1:50001"
        assert settings["redis"] == "redis://127.0.0.1:50002"
    for command in place.programs:
        folder = Path(command[command.index("--splits") + 1])
        assert folder.is_absolute()
        assert cluster.ROOT not in folder.parents
    (replay,) = (command for command in place.programs if command[0].endswith(".replay"))
    assert replay[replay.index("--broker") + 1] == "127.0.0.1:19092"


def change(name: str, value: object) -> Callable[[Place], None]:
    return lambda place: setattr(place, name, value)


@pytest.mark.parametrize(
    ("changed", "problem"),
    [
        (change("symptom", "The event does not fit the history"), "stopped for another reason"),
        (change("deleted", "0"), "One history had to be deleted, and it was 0"),
        (change("histories", "12"), "'How to confirm' did not show '11'"),
        (change("wrong_step", None), "Nothing noticed the wrong step"),
        (change("rebuilt", "11"), "'How to know that it ended' did not show '12'"),
    ],
)
def test_an_exercise_that_proves_nothing_is_an_error(
    place: Place, tmp_path: Path, changed: Callable[[Place], None], problem: str
) -> None:
    changed(place)
    with pytest.raises(ExerciseError, match=problem):
        run(place, "history-lost", tmp_path)
    (path,) = tmp_path.iterdir()
    record = json.loads(path.read_text(encoding="utf-8"))
    assert not record["finished"]
    assert problem in record["problem"]


def test_a_wrong_step_that_fails_for_another_reason_was_not_noticed(
    place: Place, tmp_path: Path
) -> None:
    place.wrong_step = "An updater stopped"
    with pytest.raises(cluster.ClusterError, match="An updater stopped"):
        run(place, "history-lost", tmp_path)


@pytest.mark.parametrize(
    ("version", "problem"),
    [(1, "did not save the card"), (exercise_features.SAVED_VERSION, "did not notice")],
)
def test_an_updater_that_never_gets_there_is_an_error(
    place: Place, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: int, problem: str
) -> None:
    monkeypatch.setattr(exercise_features, "NOTICE_SECONDS", 0.05)
    monkeypatch.setattr("exercise_features.Updater.update_next", lambda *_: True)
    place.version = version
    with pytest.raises(ExerciseError, match=problem):
        run(place, "broker-down", tmp_path)


def test_a_runbook_that_never_compares_is_refused(
    place: Place, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = (("docker", "compose", "ps"),)
    runbook = exercise.Runbook(commands, commands, commands)
    monkeypatch.setattr(exercise, "read_runbook", lambda _: runbook)
    with pytest.raises(ExerciseError, match="never compare"):
        run(place, "broker-down", tmp_path)
    assert place.calls == []


def test_a_problem_ends_the_command_with_one(
    place: Place,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    place.symptom = "Something else"
    monkeypatch.setattr("signal.signal", lambda *_: None)
    arguments = ["exercise_features.py", "broker-down", "--records", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", arguments)
    assert exercise_features.main() == 1
    assert "stopped for another reason" in capsys.readouterr().err


def test_every_card_has_a_past_and_transactions_to_come(tmp_path: Path) -> None:
    exercise_features.write_splits(tmp_path)
    checksums = manifest_checksums(tmp_path, (TRAIN, VALIDATION))
    train, validation = (read_split(tmp_path, name, checksums[name]) for name in checksums)
    for part in (train, validation):
        assert part["card_id"].nunique() == exercise_features.CARDS
        assert (part["card_id"] == exercise_features.LOST_CARD).sum() > 5
        assert len(final_histories(part)) == exercise_features.CARDS
    assert train["trans_date_trans_time"].max() < validation["trans_date_trans_time"].min()
    with pytest.raises(SplitFileError):
        manifest_checksums(tmp_path, ("test",))


def test_the_private_broker_tells_the_port_that_the_exercise_uses() -> None:
    text = exercise.COMPOSE_FILES[1].read_text(encoding="utf-8")
    port = exercise_features.BROKER.partition(":")[2]
    assert f"--advertise-kafka-addr={exercise_features.BROKER}" in text
    assert f"--kafka-addr=0.0.0.0:{port}" in text
    assert f'["{exercise_features.BROKER}:{port}"]' in text
    assert "9092:9092" not in text.replace("19092", "")
