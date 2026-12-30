"""The load test in the cluster, short and with a small model. Its times mean nothing here."""

from collections.abc import Iterator
from importlib import import_module
from pathlib import Path
from typing import Any

import pytest

import benchmark_cluster
import benchmark_service
import cluster
from benchmark_cluster import Service, attack, deployed, ready_pods, store_of, write_requests
from benchmark_cluster_report import Case, ClusterRun, read_settings
from fraud_platform.registry.package import read_package

pytestmark = pytest.mark.cluster

KEY = "k" * 32
RATE, SECONDS = 10, 8


class Bench:
    def __init__(self, service: Service, requests: Path, store: dict[str, str]) -> None:
        self.service = service
        self._store = store
        self._requests = requests
        self._image = read_settings(benchmark_cluster.SETTINGS).image

    def run(self, event: str | None, seconds: int = SECONDS) -> ClusterRun:
        content: dict[str, Any] = {"name": "short", "pods": 2, "rate": RATE, "settle": 2}
        case = Case.model_validate({**content, "seconds": seconds, "event": event})
        address = f"http://{cluster.NODE}:{benchmark_cluster.NODE_PORT}{benchmark_cluster.PATH}"
        found = attack(
            self._image, "kind", address, self._requests, KEY, case, lambda: False, self._store
        )
        run = ClusterRun.model_validate({**found, "round": 1})
        asked = run.predictions + sum(run.failures.values())
        assert abs(asked - RATE * seconds) <= 2
        # Slow answers of a busy machine are fine. A wrong one never is.
        assert "wrong_answer" not in run.failures
        assert run.predictions > 0
        return run


@pytest.fixture(scope="module")
def bench(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Bench]:
    folder = tmp_path_factory.mktemp("load")
    with pytest.MonkeyPatch.context() as patch:
        # The helpers are beside the unit tests, which may not be part of this run.
        patch.syspath_prepend(cluster.ROOT / "tests" / "unit")
        digest: str = import_module("small_package").write_small_package(folder / "package")
        rows = import_module("training_data").synthetic_transactions()
        patch.setattr(benchmark_service, "ROWS", 50)
        patch.setattr(benchmark_service, "CLOSEST", 1)
        train, validation = rows.head(1000), rows.iloc[1000:1400].reset_index(drop=True)
        package = read_package(folder / "package", digest)
        asked = benchmark_service.asked_rows(package, train, validation)
        assert asked.histories
        image = cluster.push_package(folder / "package", digest)
        with (
            store_of(folder, asked) as (store, containers),
            deployed(image, store, folder, KEY) as service,
        ):
            service.scale(2)
            yield Bench(service, write_requests(asked, folder), containers)


def names() -> set[str]:
    return {pod["metadata"]["name"] for pod in ready_pods()}


def test_every_pod_answers_and_its_work_is_measured(bench: Bench) -> None:
    run = bench.run(event=None)
    assert (len(run.pods), run.ready_pods, run.event_seconds) == (2, 2, None)
    # Each request has a connection of its own, so both get some.
    assert all(pod.answered > 0 for pod in run.pods)
    assert all(0 < pod.cpu_seconds < SECONDS + 5 for pod in run.pods)
    assert all(50 < pod.peak_memory_mb <= 512 for pod in run.pods)
    assert set(run.pod_counts) == {2}
    assert run.services.keys() == {"feast", "redis"}
    for name, use in run.services.items():
        cpus, memory = benchmark_service.AROUND[name]
        assert 0 < use.cpu_seconds < cpus * (SECONDS + 5)
        assert 1 < use.peak_memory_mb <= memory


def test_an_update_replaces_every_pod_during_the_load(bench: Bench) -> None:
    before = names()
    run = bench.run(event="update", seconds=60)
    assert run.event_seconds is not None
    assert run.event_seconds < 60
    assert (len(names()), before & names()) == (2, set())


def test_a_removed_pod_gets_a_replacement_during_the_load(bench: Bench) -> None:
    before = names()
    bench.run(event="removal", seconds=30)
    assert (len(names()), len(before & names())) == (2, 1)


def test_a_killed_pod_starts_again_during_the_load(bench: Bench) -> None:
    before, restarts = names(), benchmark_cluster.restarts()
    bench.run(event="kill", seconds=30)
    # The same pod, with another process.
    assert names() == before
    assert benchmark_cluster.restarts() == restarts + 1


def test_automatic_scaling_begins_from_its_fewest_pods(bench: Bench) -> None:
    bench.service.scale(3)
    assert len(names()) == 3
    bench.service.scale(None)
    assert len(names()) == benchmark_cluster.SCALING["min"]
    assert benchmark_cluster.kubectl("get", "hpa", "--output", "name")
    bench.service.scale(1)
    assert len(names()) == 1
    assert benchmark_cluster.kubectl("get", "hpa", "--output", "name") == ""
