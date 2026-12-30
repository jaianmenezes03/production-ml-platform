"""Loses MLflow while the service answers the normal load, and follows the runbook as written.

It needs the cluster of `tools/cluster.py`. MLflow is a private server with a copy of the store, and
the service is the one of `tools/exercise_service.py`. See docs/runbooks/README.md.
"""

import argparse
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from pathlib import Path

import httpx

import check_job
import cluster
import exercise
import exercise_service
from exercise import Command, ExerciseError, Moment, Record, Runbook
from exercise_load import Load
from exercise_service import Package
from fraud_platform.registry.answers import SUFFIX
from fraud_platform.registry.package import PackageError

NAME = "mlflow-down"
# Where MLflow keeps both when it starts in a folder without other settings.
DATABASE, FILES = "mlflow.db", "mlartifacts"
# Always the same, so that the next exercise deletes the copy of one that was killed.
PLACE = cluster.ROOT / "artifacts" / "exercise-mlflow"
TIED = Path(__file__).with_name("tied_process.py")
CAUSE = "No MLflow server answered"
START_SECONDS = 120
COMMAND_SECONDS = 180
END_SECONDS = 30
PAUSE = 0.3


class Server:
    """The commands of the runbook go to this server, whatever the shell says about MLflow."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._port = free_port()
        self._process: subprocess.Popen[bytes] | None = None

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    def start(self) -> None:
        self._start(exercise.START_MLFLOW)

    def lose(self) -> None:
        """It ends without a signal that it can handle. The files stay."""
        if self._process is None:
            return
        if self._process.stdin is not None:
            self._process.stdin.close()
        self._process.wait(timeout=END_SECONDS)
        self._process = None

    def follow(self, commands: Sequence[Command]) -> str:
        """What the commands said. The one that starts the server stays running."""
        said = []
        for command in commands:
            if command == exercise.START_MLFLOW:
                self._start(command)
            elif command == exercise.READ_CHAMPION:
                said.append(self.run(command)[1])
            else:
                raise ExerciseError(f"'{' '.join(command)}' is not a command of MLflow")
        return "\n".join(said)

    def run(self, command: Command) -> tuple[int, str]:
        """The exit code and the text that a person sees."""
        try:
            result = subprocess.run(
                here(command),
                cwd=self._folder,
                env=self._environment(),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=COMMAND_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ExerciseError(
                f"'{' '.join(command)}' did not end in {COMMAND_SECONDS} seconds"
            ) from None
        return result.returncode, result.stdout.strip()

    def _start(self, command: Command) -> None:
        if self._process is not None:
            raise ExerciseError("The server is already running")
        port = command.index("--port") + 1
        own = (*command[:port], str(self._port), *command[port + 1 :])
        with (self._folder / "server.log").open("ab") as log:
            self._process = subprocess.Popen(
                [sys.executable, str(TIED), *here(own)],
                cwd=self._folder,
                env=self._environment(),
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        self._wait_until_ready(self._process)

    def _wait_until_ready(self, process: "subprocess.Popen[bytes]") -> None:
        limit = time.monotonic() + START_SECONDS
        while time.monotonic() < limit and process.poll() is None:
            try:
                if httpx.get(f"{self.address}/health", timeout=2, trust_env=False).is_success:
                    return
            except httpx.HTTPError:
                time.sleep(PAUSE)
        log = (self._folder / "server.log").read_text(encoding="utf-8", errors="replace")
        raise ExerciseError(f"MLflow did not start: {log[-2000:]}")

    def _environment(self) -> dict[str, str]:
        return private_environment(os.environ, self.address)


def private_environment(shell: Mapping[str, str], address: str) -> dict[str, str]:
    """Any setting of MLflow in the shell could point to the real store."""
    kept = {name: value for name, value in shell.items() if "MLFLOW" not in name.upper()}
    return {
        **kept,
        "MLFLOW_TRACKING_URI": address,
        "MLFLOW_DISABLE_TELEMETRY": "true",
        # They have processes of their own, and nothing here uses them.
        "MLFLOW_SERVER_ENABLE_JOB_EXECUTION": "false",
    }


def here(command: Command) -> Command:
    """`uv run` would look for a project in the private folder. This is the same Python."""
    program = command[2:]
    return (sys.executable, *(program[1:] if program[0] == "python" else ("-m", *program)))


def free_port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port: int = free.getsockname()[1]
        return port


def copy_store(store: Path, target: Path) -> None:
    """The original is only read, and its server can go on running."""
    database = store / DATABASE
    if not database.is_file() or not (store / FILES).is_dir():
        raise ExerciseError(f"{store} does not have {DATABASE} and {FILES}")
    target.mkdir(parents=True)
    with (
        closing(sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)) as original,
        closing(sqlite3.connect(target / DATABASE)) as copy,
    ):
        original.backup(copy)
    shutil.copytree(store / FILES, target / FILES)


def remove_place() -> None:
    """Windows keeps the files of a process for a moment after its end."""
    limit = time.monotonic() + END_SECONDS
    while PLACE.exists():
        try:
            shutil.rmtree(PLACE)
        except OSError as error:
            if time.monotonic() > limit:
                raise ExerciseError(f"{PLACE} could not be deleted: {error}") from None
            time.sleep(PAUSE)


@contextmanager
def private_server(store: Path) -> Iterator[Server]:
    """Only with the lock, because it first deletes what an exercise that was killed left."""
    remove_place()
    try:
        copy_store(store, PLACE)
        server = Server(PLACE)
        try:
            server.start()
            yield server
        finally:
            with exercise.uninterrupted():
                server.lose()
    finally:
        with exercise.uninterrupted():
            remove_place()


def champion_in(said: str) -> str:
    """MLflow writes lines of its own before it, and some have the time."""
    return said[said.find("version: ") :] if "version: " in said else ""


def is_clear(code: int, said: str) -> bool:
    """The error is the last line, and not the end of a traceback."""
    return code == 1 and said.rpartition("\n")[2].startswith(CAUSE)


def read_champion(server: Server, digest: str) -> tuple[str, str]:
    """What the command shows, and the number of the version."""
    code, said = server.run(exercise.READ_CHAMPION)
    shown = champion_in(said)
    if code != 0:
        raise ExerciseError(f"The champion could not be read before the failure: {said}")
    lines = dict(line.split(": ", 1) for line in shown.splitlines() if ": " in line)
    if lines.get("digest") != digest:
        raise ExerciseError("The package is not the one of the champion of this store")
    return shown, lines["version"].rpartition(" ")[2]


def pack(server: Server, number: str, digest: str, folder: Path) -> tuple[int, str]:
    """The step of a release that needs MLflow. `poe release` would use the main namespace."""
    program = ("uv", "run", "python", "-m", "fraud_platform.registry.pack")
    return server.run((*program, number, digest, str(folder / "package")))


def carry_out(
    runbook: Runbook, record: Record, server: Server, package: Package, load: Load
) -> None:
    before, number = read_champion(server, package.digest)
    load.wait_for_right_answers(exercise_service.START_SECONDS)
    load.begin_count()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        # From before the command, so that no time looks shorter than it was.
        start = Moment.now()
        try:
            server.lose()
            record.mark("failure", start)
            code, said = pack(server, number, package.digest, folder)
            if not is_clear(code, said):
                raise ExerciseError(f"The package did not fail with a clear error: {code}, {said}")
            record.mark("detection")
            if left := sorted(path.name for path in folder.iterdir()):
                raise ExerciseError(f"The package that failed left {', '.join(left)}")
            if CAUSE not in server.follow(runbook.confirm):
                raise ExerciseError(f"'{exercise.CONFIRM}' did not show '{CAUSE}'")
            server.follow(runbook.steps)
            if champion_in(server.follow(runbook.ended)) != before:
                raise ExerciseError("The champion is not the one from before the failure")
            record.mark("recovery")
            code, said = pack(server, number, package.digest, folder)
            if code != 0:
                raise ExerciseError(f"The same package failed after the steps: {said}")
            # It also says if the client stopped, which would look like a service without errors.
            load.wait_for_right_answers(exercise_service.RECOVERY_SECONDS)
        finally:
            record.add("load", load.counts())
    counts = load.counts()
    if counts["wrong"] or counts["errors"]:
        raise ExerciseError(
            f"Callers noticed that MLflow was down: {counts['wrong']} {counts['errors']}"
        )


def run_exercise(package: Package, store: Path, values: Sequence[Path], records: Path) -> Path:
    """Gives back the record. It says that the exercise finished only after its place is gone."""
    runbook = exercise.read_runbook(exercise.RUNBOOKS / f"{NAME}.md")
    answers = package.read_answers()
    cluster.require_tools()
    with exercise.recorded(NAME, records) as record, private_server(store) as server:
        # Before the pods, which take minutes.
        read_champion(server, package.digest)
        image = cluster.push_package(package.folder, package.digest)
        check = check_job.push_check()
        with exercise_service.private_service(package, image, values) as service:
            with Load(exercise_service.ADDRESS, service.key, answers) as load:
                carry_out(runbook, record, server, package, load)
            exercise_service.require_good(service, image, check, record)
    return record.path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="The champion, written by registry.pack")
    parser.add_argument("digest", help="The digest of its model")
    parser.add_argument(
        "--store",
        type=Path,
        default=cluster.ROOT,
        help=f"The folder with {DATABASE} and {FILES}, which is only copied",
    )
    parser.add_argument("--values", type=Path, action="append", default=[], help="More Helm values")
    parser.add_argument(
        "--records", type=Path, default=exercise.RECORDS, help="The folder of the record"
    )
    arguments = parser.parse_args()
    folder: Path = arguments.package.resolve()
    package = Package(folder, arguments.digest, folder.with_name(folder.name + SUFFIX))
    # Without this the process would end at once and leave everything running.
    signal.signal(signal.SIGTERM, exercise.stop)
    try:
        path = run_exercise(package, arguments.store, arguments.values, arguments.records)
    except (ExerciseError, cluster.ClusterError, PackageError, httpx.HTTPError) as error:
        sys.stderr.write(f"{error}\n")
        return 1
    sys.stdout.write(f"{path.read_text(encoding='utf-8')}{path}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
