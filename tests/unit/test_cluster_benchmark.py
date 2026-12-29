"""The load test of the cluster without a cluster. The rest is in `tests/load`."""

import json
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError
from test_benchmarks import a_load, a_report

import benchmark_cluster
import benchmark_model
import cluster
from benchmark_cluster import SETTINGS, Seen, Stopped, attack, result_of
from benchmark_cluster_report import (
    Case,
    ClusterReport,
    ClusterRun,
    LoadSettings,
    is_within_limits,
    read_settings,
    verdicts,
)
from benchmark_service import Asked

CASE = {"name": "steady", "pods": 2, "rate": 50, "settle": 1, "seconds": 20, "event": None}
KILL = {**CASE, "name": "killed", "event": "kill"}
POD = {"answered": 500, "cpu_seconds": 5.0, "peak_memory_mb": 200.0}
SERVICES = {
    "feast": {"cpu_seconds": 8.0, "peak_memory_mb": 300.0},
    "redis": {"cpu_seconds": 1.0, "peak_memory_mb": 20.0},
}


def a_cluster_run(case: str, number: int, failed: int = 0, **changes: object) -> dict[str, Any]:
    is_kill = case == "killed"
    return {
        "case": case,
        "round": number,
        "predictions": 1000 - failed,
        "failures": {"timeout": failed} if failed else {},
        "p50_ms": 10.0,
        "p95_ms": 50.0,
        "p99_ms": 100.0,
        "longest_ms": 120.0,
        "pods": [] if is_kill else [POD, POD],
        "services": {} if is_kill else SERVICES,
        "pod_counts": [] if is_kill else [2, 2],
        "ready_pods": 2,
        "event_seconds": 3.0 if is_kill else None,
        **changes,
    }


def a_cluster_report() -> dict[str, Any]:
    base = a_report()
    numbers = (1, 2, 3)
    return {
        **{name: base[name] for name in ("commit", "image", "model_digest", "machine")},
        "format": 1,
        "level": "cluster",
        "limits": {"cpus": 1.0, "memory_mb": 512},
        "requests": {"cpus": 0.25, "memory_mb": 384},
        "max_pods": 2,
        "around": {
            "client": {"cpus": 1.0, "memory_mb": 256},
            "feast": {"cpus": 2.0, "memory_mb": 1024},
            "redis": {"cpus": 0.5, "memory_mb": 512},
        },
        "own_containers": ["node"],
        "settings": {"image": f"k6@sha256:{'a' * 64}", "rounds": 3, "cases": [CASE, KILL]},
        "sample_seconds": 5.0,
        "rounds": [a_load(number) for number in numbers],
        "discarded": [{**a_load(2, during=9.0), "reason": "during"}],
        "runs": [a_cluster_run(case, one) for case in ("steady", "killed") for one in numbers],
    }


def test_settings_have_every_case_of_the_plan() -> None:
    settings = read_settings(SETTINGS)
    assert {case.event for case in settings.cases} == {None, "update", "removal", "kill"}
    # One pod, more pods and automatic scaling, at the normal load and at the peak of ADR-014.
    steady = {(case.pods, case.rate) for case in settings.cases if case.event is None}
    assert {(1, 50), (1, 150), (2, 150), (None, 50), (None, 150)} <= steady
    for case in settings.cases:
        if case.event is not None:
            # ADR-014 judges them at the normal load, and a kill for the next 60 seconds.
            assert case.rate == 50
            assert case.seconds == 60 or case.event == "update"
    most = yaml.safe_load((cluster.DEPLOY / "fraud-api/values.yaml").read_text(encoding="utf-8"))
    assert max(case.pods or 0 for case in settings.cases) <= most["autoscaling"]["max"]


def test_two_cases_with_a_name_are_refused() -> None:
    content = a_cluster_report()["settings"]
    with pytest.raises(ValidationError, match="same name"):
        LoadSettings.model_validate({**content, "cases": [CASE, CASE]})


def test_only_failures_of_the_judged_time_count() -> None:
    seen = Seen()
    lines = [
        '{"phase":"settle","failure":"timeout"}',
        '{"judged":true}',
        '{"phase":"judged","failure":"timeout"}',
        '{"phase":"judged","failure":"wrong_answer"}',
        "Request Failed",
        "17",
    ]
    assert [seen.add(line) for line in lines] == [False, True, False, False, False, False]
    assert seen.failures == {"timeout": 1, "wrong_answer": 1}
    assert seen.others == ["Request Failed", "17"]


def a_summary(answered: int, started: int, dropped: int = 0) -> dict[str, Any]:
    times = {"count": answered, "med": 1, "p(95)": 2, "p(99)": 3, "max": 4} if answered else {}
    return {"answered": times, "started": started, "dropped": dropped}


def test_every_request_is_an_answer_or_a_failure() -> None:
    found = result_of(a_summary(8, 10, dropped=3), Counter(timeout=2))
    assert (found["predictions"], found["failures"]) == (8, {"timeout": 2, "dropped": 3})
    assert (found["p50_ms"], found["longest_ms"]) == (1.0, 4.0)
    assert result_of(a_summary(0, 1), Counter(timeout=1))["p95_ms"] is None
    with pytest.raises(cluster.ClusterError, match="started 10 requests, but 8"):
        result_of(a_summary(8, 10), Counter(timeout=1))


@pytest.mark.parametrize(
    ("event", "changes", "is_within"),
    [
        (None, {}, True),
        (None, {"p95_ms": 50.1}, False),
        (None, {"p99_ms": 100.1}, False),
        # Under 0.1%, and one of 1,000 is not under.
        (None, {"failed": 1}, False),
        ("update", {"failed": 1}, True),
        ("removal", {"failed": 2}, False),
        # The times of ADR-014 are not for an event.
        ("removal", {"p95_ms": 90.0}, True),
        ("kill", {"failed": 10}, True),
        ("kill", {"failed": 11}, False),
    ],
)
def test_limits_are_the_ones_of_the_decision(
    event: str | None, changes: dict[str, Any], is_within: bool
) -> None:
    case = Case.model_validate({**CASE, "event": event})
    run = ClusterRun.model_validate(a_cluster_run("steady", 1, **changes))
    assert is_within_limits(case, run) == is_within


def test_service_that_answers_nothing_is_not_within_the_limits() -> None:
    times = dict.fromkeys(("p50_ms", "p95_ms", "p99_ms", "longest_ms"))
    run = ClusterRun.model_validate(a_cluster_run("steady", 1, failed=1000, **times))
    assert (run.failed, run.cpu_seconds_per_1000) == (1.0, None)
    assert not is_within_limits(Case.model_validate(CASE), run)


def test_report_has_a_verdict_for_each_case_and_round() -> None:
    content = a_cluster_report()
    content["runs"][1]["p95_ms"] = 51.0
    report = ClusterReport.model_validate(content)
    assert verdicts(report) == {"steady": [True, False, True], "killed": [True, True, True]}
    assert report.runs[0].cpu_seconds_per_1000 == 10.0
    assert report.cpus == 5.5


def test_incomplete_cluster_report_is_refused() -> None:
    changes: tuple[tuple[Callable[[dict[str, Any]], object], str], ...] = (
        (lambda content: content["runs"].pop(), "one run in every round"),
        (lambda content: content["runs"].append(content["runs"][0]), "one run in every round"),
        (lambda content: content["rounds"].pop(), "for every round"),
        (lambda content: content["discarded"][0].update(a_load(2)), "without a reason"),
        (lambda content: content["runs"][0].update(event_seconds=1.0), "the event of its case"),
        (lambda content: content["runs"][3].update(event_seconds=None), "the event of its case"),
        (lambda content: content["runs"][3].update(event_seconds=20.1), "inside the judged time"),
        (lambda content: content["runs"][0].update(services={}), "the use of the store"),
        (lambda content: content["runs"][0].update(pod_counts=[]), "the use of the store"),
        (lambda content: content["runs"][3].update(services=SERVICES), "the use of the store"),
        (lambda content: content["runs"][3].update(pod_counts=[2]), "the use of the store"),
        (lambda content: content["runs"][0].update(predictions=900), "the rate of the case"),
        (lambda content: content["runs"][0].update(p95_ms=None), "only when something"),
        (lambda content: content["runs"][0].update(predictions=0), "only when something"),
    )
    for change, message in changes:
        content = a_cluster_report()
        change(content)
        with pytest.raises(ValidationError, match=message):
            ClusterReport.model_validate(content)


def test_own_containers_are_not_the_load_of_others(monkeypatch: pytest.MonkeyPatch) -> None:
    load = {"container_cpus": {"node": 0.9, "redis": 0.1}, "machine_cpus": 2.0, "of_cpus": 12}
    monkeypatch.setattr(benchmark_model, "background_load", lambda: load)
    assert not benchmark_model.read_load().is_quiet
    found = benchmark_model.read_load(["node"])
    assert (found.container_cpus, found.machine_cpus, found.is_quiet) == ({"redis": 0.1}, 2.0, True)


K6 = """
import json, sys, time
def say(**line): print(json.dumps(line), file=sys.stderr, flush=True)
say(phase="settle", failure="timeout")
say(judged=True)
say(phase="judged", failure="timeout")
time.sleep({seconds})
times = {{"count": 9, "med": 1, "p(95)": 2, "p(99)": 3, "max": 4}}
print(json.dumps(dict(answered=times, started=10, dropped=0)))
sys.exit({code})
"""


@pytest.fixture
def k6(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Callable[[Callable[[], bool]], Any]]:
    """Another program in the place of k6, and an event that only leaves a mark."""
    original = subprocess.Popen
    events: list[str] = []
    killed: list[tuple[str, ...]] = []
    running: list[Any] = []

    def prepare(seconds: float = 0.0, code: int = 0) -> Callable[[Callable[[], bool]], Any]:
        def start(_: object, stdout: int, stderr: int, text: bool, encoding: str) -> object:
            command = [sys.executable, "-c", K6.format(seconds=seconds, code=code)]
            process = original(command, stdout=stdout, stderr=stderr, text=text, encoding=encoding)
            running.append(process)
            return process

        def stop(*command: str) -> None:
            killed.append(command)
            running[-1].kill()

        monkeypatch.setattr(subprocess, "Popen", start)
        monkeypatch.setattr(benchmark_cluster, "output_of", stop)
        monkeypatch.setitem(benchmark_cluster.EVENTS, "kill", lambda: events.append("kill"))
        monkeypatch.setattr(benchmark_cluster, "ready_pods", lambda: [{}, {}])

        def run(is_over: Callable[[], bool], content: Any = KILL) -> Any:  # noqa: ANN401
            case = Case.model_validate(content)
            store = {"feast": "the-feast"}
            found = attack(
                "k6", "kind", "http://node", Path("r/r.json"), "key", case, is_over, store
            )
            return found, events, killed

        return run

    return prepare


def test_event_happens_in_the_judged_time(k6: Callable[..., Any]) -> None:
    found, events, killed = k6()(lambda: False)
    assert (found["predictions"], found["failures"]) == (9, {"timeout": 1})
    assert (events, killed, found["ready_pods"], found["pods"]) == (["kill"], [], 2, [])
    assert found["event_seconds"] >= 0


def cgroup(cpu_seconds: float, memory_mb: int) -> str:
    return f"usage_usec {int(cpu_seconds * 1e6)}\nuser_usec 1\n{memory_mb * 2**20}\n"


@pytest.fixture
def cluster_of_two(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Two pods, with a third in the second count. Each reading has 2 more seconds of CPU."""
    pod = {"metadata": {"name": "pod-1"}}
    readings = iter([cgroup(10, 100), cgroup(12, 120)])
    counts = iter([[pod, pod]])
    calls: list[tuple[str, ...]] = []

    def run(*command: str) -> str:
        calls.append(command)
        return next(readings)

    monkeypatch.setattr(benchmark_cluster, "COUNT_SECONDS", 0.05)
    monkeypatch.setattr(benchmark_cluster, "pods", lambda: next(counts, [pod, pod, pod]))
    monkeypatch.setattr(benchmark_cluster, "ready_pods", lambda: [pod])
    monkeypatch.setattr(benchmark_cluster, "use_of", lambda _: benchmark_cluster.Use(1.0, 50.0))
    monkeypatch.setattr(benchmark_cluster, "answered_by", lambda *_: 9)
    monkeypatch.setattr(cluster, "run", run)
    return calls


def test_the_store_and_the_pods_are_measured_in_the_judged_time(
    k6: Callable[..., Any],
    cluster_of_two: list[tuple[str, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = k6(seconds=1)
    pod = {"metadata": {"name": "pod-1"}}
    monkeypatch.setattr(benchmark_cluster, "ready_pods", lambda: [pod])
    found, _, _ = run(lambda: False, CASE)
    # Only what was used between the two readings, and the peak of the last one.
    assert found["services"] == {"feast": {"cpu_seconds": 2.0, "peak_memory_mb": 120.0}}
    assert [command[:3] for command in cluster_of_two] == [("docker", "exec", "the-feast")] * 2
    assert found["pod_counts"][:2] == [2, 3]


def test_counting_the_pods_ends_when_the_load_is_stopped(
    k6: Callable[..., Any],
    cluster_of_two: list[tuple[str, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = k6(seconds=30)
    monkeypatch.setattr(benchmark_cluster, "ready_pods", list)
    began = threading.active_count()
    is_counting = threading.Event()

    def count() -> list[dict[str, Any]]:
        is_counting.set()
        return [{}]

    monkeypatch.setattr(benchmark_cluster, "pods", count)
    with pytest.raises(Stopped):
        run(is_counting.is_set, CASE)
    limit = time.monotonic() + 10
    while threading.active_count() > began and time.monotonic() < limit:
        time.sleep(0.05)
    assert threading.active_count() == began
    # Only the first reading of the store. A stopped case has no result.
    assert len(cluster_of_two) == 1


def test_the_reservation_of_a_pod_comes_from_the_chart() -> None:
    found = benchmark_cluster.reserved_by_a_pod(benchmark_cluster.CHART)
    assert (found.cpus, found.memory_mb) == (0.25, 384)
    for requests in ({"cpu": "1", "memory": "384Mi"}, {"cpu": "250m", "memory": "1Gi"}):
        with pytest.raises(ValueError, match="CPU in m and memory in Mi"):
            benchmark_cluster.reserved_by_a_pod({"resources": {"requests": requests}})


def test_load_that_gets_too_high_stops_the_container(k6: Callable[..., Any]) -> None:
    with pytest.raises(Stopped):
        k6(seconds=30)(lambda: True)


def test_k6_that_fails_is_an_error(k6: Callable[..., Any]) -> None:
    with pytest.raises(cluster.ClusterError, match="k6 failed"):
        k6(code=1)(lambda: False)


def test_callers_know_how_many_rows_are_timed(tmp_path: Path) -> None:
    asked = Asked([{"body": {}}, {"body": {}}], 1, [])
    path = benchmark_cluster.write_requests(asked, tmp_path)
    assert json.loads(path.read_text(encoding="utf-8"))["timed"] == 1
