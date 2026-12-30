"""The runbook of MLflow with a real server. The service under load is in `tests/cluster`."""

import json
import shutil
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
from small_training import write_small_champion

import exercise
import exercise_mlflow
from exercise import Command, ExerciseError, Moment, Record
from exercise_mlflow import DATABASE, FILES, Server
from exercise_service import Package

pytestmark = pytest.mark.slow

RUNBOOK = exercise.read_runbook(exercise.RUNBOOKS / "mlflow-down.md")


class FakeLoad:
    def __init__(self, **failures: dict[str, int]) -> None:
        self.failures: dict[str, dict[str, int]] = {"wrong": {}, "errors": {}, **failures}
        self.waits = 0

    def wait_for_right_answers(self, _: float) -> Moment | None:
        self.waits += 1
        return None

    def begin_count(self) -> None: ...

    def counts(self) -> dict[str, Any]:
        return {"right": 1, **self.failures}


@pytest.fixture(scope="module")
def champion(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Package]:
    root = tmp_path_factory.mktemp("champion")
    folder = root / "package"
    digest = write_small_champion(root, root / "store", folder)
    return root / "store", Package(folder, digest, root / "package.expected.json")


@pytest.fixture(autouse=True)
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(exercise_mlflow, "PLACE", tmp_path / "place")
    # What a person could have in the shell, which would reach the real server and its store.
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:9")
    monkeypatch.setenv("MLFLOW_BACKEND_STORE_URI", f"sqlite:///{tmp_path.as_posix()}/real.db")
    return tmp_path / "place"


def files_of(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def carry_out(
    folder: Path,
    champion: tuple[Path, Package],
    load: FakeLoad,
    before: Callable[[Server], None] = lambda _: None,
) -> dict[str, Any]:
    store, package = champion
    record = Record(folder / "records", "mlflow-down")
    fake: Any = load
    try:
        with exercise_mlflow.private_server(store) as server:
            before(server)
            exercise_mlflow.carry_out(RUNBOOK, record, server, package, fake)
    finally:
        content: dict[str, Any] = json.loads(record.path.read_text(encoding="utf-8"))
    return content


def test_the_runbook_brings_back_the_same_champion(
    champion: tuple[Path, Package], tmp_path: Path, place: Path
) -> None:
    before = files_of(champion[0])
    load = FakeLoad()
    content = carry_out(tmp_path, champion, load)
    assert list(content["times"]) == ["failure", "detection", "recovery"]
    seconds = [event["seconds_after_failure"] for event in content["times"].values()]
    assert 0 == seconds[0] < seconds[1] < seconds[2]
    assert content["load"]["right"] == 1
    # Before the failure and after the recovery.
    assert load.waits == 2
    assert not place.exists()
    assert not (tmp_path / "real.db").exists()
    assert files_of(champion[0]) == before


def test_steps_that_start_an_empty_store_did_not_recover(
    champion: tuple[Path, Package], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first thing that the runbook says never to do."""

    def lose_the_files_too(server: Server) -> None:
        lose = server.lose

        def lose_all() -> None:
            lose()
            (exercise_mlflow.PLACE / DATABASE).unlink(missing_ok=True)

        monkeypatch.setattr(server, "lose", lose_all)

    with pytest.raises(ExerciseError, match="not the one from before the failure"):
        carry_out(tmp_path, champion, FakeLoad(), before=lose_the_files_too)


DIGEST = "d" * 64
NOTICE = "2026/12/29 17:00:00 INFO mlflow: version of something else"
SHOWN = f"version: fraud-model 1\ndigest: {DIGEST}"
LOST = "No MLflow server answered at x"


class FakeServer:
    """Says what the test chose for each command, while MLflow is down and after it is back."""

    def __init__(self, *, failed: tuple[int, str] = (1, LOST), leaves: bool = False) -> None:
        self.down = False
        self.failed = failed
        self.leaves = leaves
        self.shown_down = LOST
        self.read_code = 0
        self.shown_after = SHOWN
        self.packed = 0

    def lose(self) -> None:
        self.down = True

    def run(self, command: Command) -> tuple[int, str]:
        if command == exercise.READ_CHAMPION:
            return self.read_code, f"{NOTICE}\n{SHOWN}"
        assert command[-3:-1] == ("1", DIGEST)
        if not self.down:
            return self.packed, "packed"
        if self.leaves:
            Path(command[-1]).mkdir()
        return self.failed[0], f"{NOTICE}\n{self.failed[1]}"

    def follow(self, commands: Sequence[Command]) -> str:
        if commands == RUNBOOK.steps:
            self.down = False
            return ""
        return self.shown_down if self.down else f"another notice\n{self.shown_after}"


def carry_out_with(
    folder: Path, server: FakeServer, load: FakeLoad | None = None, digest: str = DIGEST
) -> None:
    fakes: tuple[Any, Any] = server, load or FakeLoad()
    package = Package(folder, digest, folder)
    record = Record(folder / "records", "one")
    exercise_mlflow.carry_out(RUNBOOK, record, fakes[0], package, fakes[1])


def test_what_mlflow_adds_to_the_text_changes_nothing(tmp_path: Path) -> None:
    carry_out_with(tmp_path, FakeServer())


@pytest.mark.parametrize("failures", [{"errors": {"timeout": 1}}, {"wrong": {"the score": 1}}])
def test_a_caller_that_noticed_is_an_error(
    tmp_path: Path, failures: dict[str, dict[str, int]]
) -> None:
    with pytest.raises(ExerciseError, match=r"noticed that MLflow was down.*(timeout|the score)"):
        carry_out_with(tmp_path, FakeServer(), FakeLoad(**failures))


def test_a_package_of_another_champion_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ExerciseError, match="not the one of the champion"):
        carry_out_with(tmp_path, FakeServer(), digest="0" * 64)


@pytest.mark.parametrize(
    ("failed", "leaves", "problem"),
    [
        ((0, LOST), False, "did not fail with a clear error"),
        ((1, f"TrackingUnavailableError: {LOST}"), False, "did not fail with a clear error"),
        ((1, LOST), True, "The package that failed left package"),
    ],
)
def test_a_command_that_fails_badly_is_an_error(
    tmp_path: Path, failed: tuple[int, str], leaves: bool, problem: str
) -> None:
    with pytest.raises(ExerciseError, match=problem):
        carry_out_with(tmp_path, FakeServer(failed=failed, leaves=leaves))


def test_a_runbook_that_does_not_show_the_cause_is_an_error(tmp_path: Path) -> None:
    server = FakeServer()
    server.shown_down = SHOWN
    with pytest.raises(ExerciseError, match="did not show 'No MLflow server answered'"):
        carry_out_with(tmp_path, server)


def test_a_package_that_still_fails_after_the_steps_is_an_error(tmp_path: Path) -> None:
    server = FakeServer()
    server.packed = 1
    with pytest.raises(ExerciseError, match="failed after the steps"):
        carry_out_with(tmp_path, server)


def test_another_champion_after_the_steps_is_an_error(tmp_path: Path) -> None:
    server = FakeServer()
    server.shown_after = SHOWN.replace("model 1", "model 2")
    with pytest.raises(ExerciseError, match="not the one from before the failure"):
        carry_out_with(tmp_path, server)


def test_a_champion_that_cannot_be_read_before_the_failure_is_an_error(tmp_path: Path) -> None:
    server = FakeServer()
    server.read_code = 1
    with pytest.raises(ExerciseError, match="could not be read before the failure"):
        carry_out_with(tmp_path, server)
    assert not server.down


def test_no_setting_of_the_shell_reaches_the_private_server() -> None:
    shell = {
        "PATH": "kept",
        "MLFLOW_BACKEND_STORE_URI": "sqlite:///real.db",
        "_MLFLOW_SERVER_FILE_STORE": "real",
        "mlflow_tracking_password": "secret",
    }
    assert exercise_mlflow.private_environment(shell, "http://private") == {
        "PATH": "kept",
        "MLFLOW_TRACKING_URI": "http://private",
        "MLFLOW_DISABLE_TELEMETRY": "true",
        "MLFLOW_SERVER_ENABLE_JOB_EXECUTION": "false",
    }


def test_the_commands_of_the_runbook_run_with_the_same_python() -> None:
    champion = (sys.executable, "-m", "fraud_platform.registry.champion")
    assert exercise_mlflow.here(exercise.READ_CHAMPION) == champion
    server = exercise_mlflow.here(exercise.START_MLFLOW)
    assert server[:4] == (sys.executable, "-m", "mlflow", "server")


def test_a_store_that_is_being_written_is_copied_whole(tmp_path: Path) -> None:
    store = tmp_path / "store"
    (store / FILES).mkdir(parents=True)
    (store / FILES / "model").write_bytes(b"model")
    with closing(sqlite3.connect(store / DATABASE)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE runs (name TEXT)")
        writer.execute("INSERT INTO runs VALUES ('kept')")
        writer.commit()
        writer.execute("INSERT INTO runs VALUES ('not yet')")
        # The first row is still only in the file beside the database.
        exercise_mlflow.copy_store(store, tmp_path / "copy")
    with closing(sqlite3.connect(tmp_path / "copy" / DATABASE)) as copy:
        assert copy.execute("SELECT name FROM runs").fetchall() == [("kept",)]
    assert (tmp_path / "copy" / FILES / "model").read_bytes() == b"model"


@pytest.mark.parametrize("missing", [DATABASE, FILES])
def test_a_folder_that_is_not_a_store_is_refused(tmp_path: Path, missing: str) -> None:
    store = tmp_path / "store"
    (store / FILES).mkdir(parents=True)
    (store / DATABASE).touch()
    if missing == FILES:
        shutil.rmtree(store / FILES)
    else:
        (store / DATABASE).unlink()
    with (
        pytest.raises(ExerciseError, match=r"does not have mlflow\.db and mlartifacts"),
        exercise_mlflow.private_server(store),
    ):
        pytest.fail("It used a folder without a store")
    # SQLite would create it.
    assert (store / DATABASE).exists() == (missing == FILES)


def test_only_the_commands_of_mlflow_are_followed(tmp_path: Path) -> None:
    with pytest.raises(ExerciseError, match="is not a command of MLflow"):
        Server(tmp_path).follow((("docker", "compose", "ps"),))


def answers(address: str) -> bool:
    try:
        return httpx.get(address, timeout=2, trust_env=False).is_success
    except httpx.HTTPError:
        return False


def test_nothing_is_left_running_when_the_exercise_is_killed(tmp_path: Path) -> None:
    """The parent is killed, and its server and the child of it have to end too."""
    port = exercise_mlflow.free_port()
    serve = [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"]
    child = f"import subprocess; subprocess.run({serve!r})"
    tied = [sys.executable, str(exercise_mlflow.TIED), sys.executable, "-c", child]
    parent = (
        "import subprocess, time\n"
        f"process = subprocess.Popen({tied!r}, stdin=subprocess.PIPE)\n"
        "time.sleep(300)"
    )
    process = subprocess.Popen([sys.executable, "-c", parent], cwd=tmp_path)
    address = f"http://127.0.0.1:{port}"
    try:
        wait_until(lambda: answers(address))
    finally:
        process.kill()
        process.wait()
    wait_until(lambda: not answers(address))


def test_a_tied_command_gives_back_its_exit_code() -> None:
    command = [
        sys.executable,
        str(exercise_mlflow.TIED),
        sys.executable,
        "-c",
        "raise SystemExit(7)",
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as process:
        assert process.wait(timeout=60) == 7


def wait_until(done: Callable[[], bool]) -> None:
    limit = time.monotonic() + 30
    while not done():
        assert time.monotonic() < limit
        time.sleep(0.1)


def test_the_copy_that_a_killed_exercise_left_is_deleted(tmp_path: Path, place: Path) -> None:
    (place / "old").mkdir(parents=True)
    with (
        pytest.raises(ExerciseError, match="does not have"),
        exercise_mlflow.private_server(tmp_path),
    ):
        pytest.fail("It used a folder without a store")
    assert not place.exists()
