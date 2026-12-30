"""The incidents of the service, under the normal load and beside the shared stack."""

import json
import shutil
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest
import test_cluster
from test_own_namespace import namespaces

import cluster
import exercise
import exercise_mlflow
from fraud_platform.registry.answers import SUFFIX

pytestmark = pytest.mark.cluster

package = test_cluster.package
expected = test_cluster.expected
# The first requests to a busy machine are slow. The client waits 5 seconds.
VALUES = {"settings": {"STORE_SECONDS": "2", "DEADLINE_SECONDS": "4"}}
WRONG = "the thresholds are not the expected ones"


def shared_stack() -> str:
    """The same text means the same containers, and that none of them stopped."""
    names = cluster.run("docker", "compose", "ps", "--quiet").split()
    assert len(names) == 3
    return cluster.run("docker", "inspect", "--format", "{{.Id}} {{.State.StartedAt}}", *names)


def networks() -> set[str]:
    return set(cluster.run("docker", "network", "ls", "--format", "{{.Name}}").splitlines())


@pytest.fixture(scope="module")
def packed(package: tuple[Path, str], expected: Path) -> tuple[Path, str]:
    """As `registry.pack` leaves it."""
    folder, digest = package
    shutil.copy(expected, folder.with_name(folder.name + SUFFIX))
    return folder, digest


@pytest.mark.parametrize(
    ("name", "symptom", "wrong"),
    [
        ("service-store-down", "store_unavailable", set()),
        ("pod-killed", "connection", set()),
        ("wrong-version", WRONG, {WRONG}),
    ],
)
def test_callers_see_the_incident_and_the_runbook_ends_it(
    packed: tuple[Path, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    name: str,
    symptom: str,
    wrong: set[str],
) -> None:
    before = shared_stack(), networks(), namespaces()
    values, records = tmp_path / "values.yaml", tmp_path / "records"
    values.write_text(json.dumps(VALUES), encoding="utf-8")
    result = subprocess.run(
        [
            *(sys.executable, "tools/exercise_service.py", name, str(packed[0]), packed[1]),
            *("--values", str(values), "--records", str(records)),
        ],
        cwd=cluster.ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=700,
        check=False,
    )
    (path,) = records.iterdir()
    text = path.read_text(encoding="utf-8")
    with capsys.disabled():
        sys.stdout.write(f"\n{text}")
    assert result.returncode == 0, result.stderr
    record: dict[str, Any] = json.loads(text)
    assert record["finished"]
    assert record["release_check"] == "good"
    assert list(record["times"]) == ["failure", "detection", "recovery"]
    seconds = [event["seconds_after_failure"] for event in record["times"].values()]
    # One lost call is both the first failure and the last one.
    assert 0 == seconds[0] < seconds[1] <= seconds[2]
    load = record["load"]
    assert set(load["wrong"]) == wrong
    assert {**load["wrong"], **load["errors"]}[symptom] >= 1
    assert load["right"] >= 500
    assert (shared_stack(), networks(), namespaces()) == before


def test_callers_do_not_notice_that_mlflow_is_down(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = shared_stack(), networks(), namespaces()
    store, folder, values = (tmp_path / name for name in ("store", "package", "values.yaml"))
    values.write_text(json.dumps(VALUES), encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        # The helper is beside the unit tests, which may not be part of this run.
        patch.syspath_prepend(cluster.ROOT / "tests" / "unit")
        digest: str = import_module("small_training").write_small_champion(tmp_path, store, folder)
    records = tmp_path / "records"
    result = subprocess.run(
        [
            *(sys.executable, "tools/exercise_mlflow.py", str(folder), digest),
            *("--store", str(store), "--values", str(values), "--records", str(records)),
        ],
        cwd=cluster.ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=700,
        check=False,
    )
    assert records.exists(), result.stderr
    (path,) = records.iterdir()
    text = path.read_text(encoding="utf-8")
    with capsys.disabled():
        sys.stdout.write(f"\n{text}")
    assert result.returncode == 0, result.stderr
    record: dict[str, Any] = json.loads(text)
    assert record["finished"]
    assert record["release_check"] == "good"
    assert list(record["times"]) == ["failure", "detection", "recovery"]
    assert record["load"]["wrong"] == record["load"]["errors"] == {}
    assert record["load"]["right"] >= 500
    assert not exercise_mlflow.PLACE.exists()
    assert (shared_stack(), networks(), namespaces()) == before


def test_a_network_that_the_node_still_uses_is_deleted() -> None:
    """As after an exercise that was killed."""
    before = networks()
    stack = exercise.Stack(exercise.new_name())
    try:
        stack.compose("up", "--wait", "redis")
        cluster.connect(cluster.NODE, stack.network)
        assert stack.network in networks()
    finally:
        stack.remove()
    assert networks() == before
