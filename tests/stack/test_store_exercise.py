"""An exercise with a real failure, beside the shared stack."""

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import cluster
import exercise

pytestmark = pytest.mark.stack


def command(folder: Path) -> list[str]:
    return [sys.executable, "tools/exercise.py", "store-down", "--records", str(folder)]


def shared_stack() -> str:
    """The same text means the same containers, and that none of them stopped."""
    names = cluster.run("docker", "compose", "ps", "--quiet").split()
    assert len(names) == 3
    return cluster.run("docker", "inspect", "--format", "{{.Id}} {{.State.StartedAt}}", *names)


def left() -> list[str]:
    label = ("--format", '{{.Label "com.docker.compose.project"}}')
    kinds = (("ps", "--all"), ("volume", "ls"), ("network", "ls"))
    found = [cluster.run("docker", *kind, *label) for kind in kinds]
    return [name for name in "\n".join(found).split() if name.startswith("fraud-exercise-")]


def read(path: Path) -> dict[str, Any]:
    record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return record


def wait_for_failure(folder: Path, process: "subprocess.Popen[bytes]") -> Path:
    limit = time.monotonic() + 180
    while time.monotonic() < limit:
        assert process.poll() is None, "the exercise ended before its failure"
        for path in folder.glob("*.json"):
            if read(path)["times"]:
                return path
        time.sleep(0.1)
    raise AssertionError("the exercise did not get to the failure")


def wait_for_children() -> None:
    limit = time.monotonic() + 60
    while True:
        try:
            with exercise.one_at_a_time():
                return
        except exercise.ExerciseError:
            assert time.monotonic() < limit, "a command of the killed exercise did not end"
            time.sleep(0.5)


def test_the_runbook_recovers_a_real_failure_after_an_exercise_that_was_killed(
    tmp_path: Path,
) -> None:
    before = shared_stack()
    killed, whole = tmp_path / "killed", tmp_path / "whole"
    killed.mkdir()
    process = subprocess.Popen(command(killed), cwd=cluster.ROOT)
    try:
        path = wait_for_failure(killed, process)
    finally:
        process.kill()
        process.wait()
    assert left()
    assert not read(path)["finished"]
    wait_for_children()

    result = subprocess.run(
        command(whole), cwd=cluster.ROOT, capture_output=True, text=True, timeout=400, check=False
    )
    assert result.returncode == 0, result.stderr
    (path,) = whole.iterdir()
    record = read(path)
    assert record["finished"]
    seconds = [event["seconds_after_failure"] for event in record["times"].values()]
    assert list(record["times"]) == ["failure", "detection", "recovery"]
    assert 0 == seconds[0] < seconds[1] < seconds[2]
    # Also what the killed one had left.
    assert left() == []
    assert shared_stack() == before
