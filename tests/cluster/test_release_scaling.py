"""A release while the scaling has more pods than the minimum, under the normal load of ADR-014."""

import json
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import test_cluster
import test_rollback
from test_cluster import KEY, SERVICE, objects, pods, pods_of
from test_rollback import Command, change_thresholds, image_from

import cluster
from exercise_load import Load
from fraud_platform.registry.answers import read_expected

pytestmark = pytest.mark.cluster

package = test_cluster.package
values = test_cluster.values
expected = test_cluster.expected
records = test_rollback.records
command = test_rollback.command
built = test_rollback.built
namespace = test_rollback.namespace

FEWEST, MOST = 2, 4
# So low that the normal load of a small model always asks for the most pods.
SCALING = {"autoscaling": {"min": FEWEST, "max": MOST, "cpu": "20m"}}
# The limit of ADR-014 for a rolling update.
FAILED_SHARE = 0.001
METRICS = ("--namespace", "kube-system")


def ready_pods() -> int:
    (deployment,) = objects("deployments")
    ready: int = deployment["status"].get("readyReplicas", 0)
    return ready


def scaling_condition() -> str | None:
    (scaler,) = objects("hpa")
    conditions = scaler["status"].get("conditions", [])
    return next((one["status"] for one in conditions if one["type"] == "ScalingActive"), None)


def wait_until_scaled() -> None:
    limit = time.monotonic() + 180
    while (ready := ready_pods()) != MOST:
        assert time.monotonic() < limit, f"{ready} pods are ready: {objects('hpa')}"
        time.sleep(1)


class PodCount:
    """How many pods were ready, all the time and not only at the end."""

    def __init__(self) -> None:
        self.seen: list[int] = []
        self._problem: Exception | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run)

    def _run(self) -> None:
        try:
            while not self._stop.wait(0.5):
                self.seen.append(ready_pods())
        except Exception as error:
            self._problem = error

    def __enter__(self) -> "PodCount":
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._stop.set()
        self._thread.join()

    def fewest(self) -> int:
        # A count that stopped would look like pods that stayed.
        assert self._problem is None, self._problem
        assert len(self.seen) >= 10
        return min(self.seen)


@pytest.fixture
def scaling(tmp_path: Path) -> Path:
    path = tmp_path / "scaling.yaml"
    path.write_text(json.dumps(SCALING), encoding="utf-8")
    return path


@pytest.fixture
def load(
    namespace: None, built: str, command: Command, scaling: Path, expected: Path
) -> Iterator[Load]:
    """The first version with the most pods, which only the load asked for."""
    assert command(built, scaling) == 0
    with Load(SERVICE, KEY, read_expected(expected)) as load:
        wait_until_scaled()
        load.wait_for_right_answers(60)
        yield load


@contextmanager
def without_metrics() -> Iterator[None]:
    """Until the scaling noticed that it cannot read the CPU."""
    cluster.kubectl(*METRICS, "scale", "deployment/metrics-server", "--replicas=0")
    try:
        limit = time.monotonic() + 120
        while scaling_condition() != "False":
            assert time.monotonic() < limit, objects("hpa")
            time.sleep(1)
        yield
        # Or the release did not happen without them.
        assert scaling_condition() == "False"
    finally:
        cluster.kubectl(*METRICS, "scale", "deployment/metrics-server", "--replicas=1")
        cluster.kubectl(
            *METRICS, "rollout", "status", "deployment/metrics-server", "--timeout=120s"
        )


def require_few_failures(
    load: Load, count: PodCount, case: str, capsys: pytest.CaptureFixture[str]
) -> dict[str, Any]:
    load.wait_for_right_answers(60)
    counts = load.counts()
    failed = sum(counts["errors"].values())
    asked = counts["right"] + sum(counts["wrong"].values()) + failed
    with capsys.disabled():
        sys.stdout.write(f"\n{case}: {counts}, pods from {min(count.seen)} to {max(count.seen)}\n")
    assert failed <= asked * FAILED_SHARE, counts
    return counts


def test_a_release_keeps_the_pods_that_the_load_asked_for(
    load: Load,
    built: str,
    command: Command,
    scaling: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    new = image_from(built, "LABEL scaling=release")
    load.begin_count()
    with PodCount() as count:
        assert command(new, scaling) == 0
        counts = require_few_failures(load, count, "Release", capsys)
    assert count.fewest() == MOST
    assert counts["wrong"] == {}
    assert len(pods_of(new)) == len(pods()) == MOST


def test_a_rollback_keeps_the_pods_that_the_load_asked_for(
    load: Load,
    built: str,
    command: Command,
    package: tuple[Path, str],
    scaling: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    wrong = change_thresholds(package, tmp_path)
    load.begin_count()
    with PodCount() as count:
        assert command(wrong, scaling) == 1
        assert f"@{built}\nIt gives its expected answers" in capsys.readouterr().err
        counts = require_few_failures(load, count, "Rollback", capsys)
    assert count.fewest() == MOST
    # Or the wrong version never had pods, and nothing was rolled back under the load.
    assert set(counts["wrong"]) == {"the thresholds are not the expected ones"}
    assert len(pods_of(built)) == len(pods()) == MOST


def test_a_release_works_while_the_scaling_cannot_read_the_cpu(
    load: Load,
    built: str,
    command: Command,
    scaling: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    new = image_from(built, "LABEL scaling=without-metrics")
    with without_metrics():
        load.begin_count()
        with PodCount() as count:
            assert command(new, scaling) == 0
            counts = require_few_failures(load, count, "Release without metrics", capsys)
    assert count.fewest() == MOST
    assert counts["wrong"] == {}
    assert len(pods_of(new)) == len(pods()) == MOST
