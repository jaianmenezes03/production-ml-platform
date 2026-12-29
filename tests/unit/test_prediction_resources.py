"""The resources of 1,000 predictions. Every expected number was worked out by hand."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from test_cluster_benchmark import CASE, KILL, a_cluster_report, a_cluster_run

from benchmark_cluster_report import ClusterReport
from fraud_platform.evaluation.prediction_cost import load_premises
from prediction_resources import PREMISES, ResourceReport, build, main

NORMAL = {**CASE, "name": "normal", "pods": None, "rate": 50}
PEAK = {**CASE, "name": "peak", "pods": None, "rate": 150}


def a_source() -> dict[str, Any]:
    """20 seconds at 50 and at 150 a second, with 2 and with 4 pods, and a kill between them."""
    content = a_cluster_report()
    content["settings"]["cases"] = [NORMAL, KILL, PEAK]
    content["max_pods"] = 4
    # Its load was too high only for fewer pods.
    content["discarded"] = []
    pods = a_cluster_run("normal", 1)["pods"]
    peak = {"predictions": 3000, "pods": pods * 2, "ready_pods": 4, "pod_counts": [4, 4]}
    content["runs"] = [
        a_cluster_run(case, number, **changes)
        for case, changes in (("normal", {}), ("killed", {}), ("peak", peak))
        for number in (3, 1, 2)
    ]
    return content


def built(content: dict[str, Any], explanation: str | None = None) -> ResourceReport:
    source = ClusterReport.model_validate(content)
    return build(source, load_premises(PREMISES), explanation)


def run_of(content: dict[str, Any], case: str, number: int = 1) -> dict[str, Any]:
    [run] = [run for run in content["runs"] if (run["case"], run["round"]) == (case, number)]
    found: dict[str, Any] = run
    return found


def test_what_is_reserved_follows_the_decision() -> None:
    normal, peak = built(a_source()).cases
    # 1,000 predictions in 20 seconds, which is 1/180 of an hour.
    first = normal.rounds[0]
    assert first.average_pods == 2
    assert first.reserved_answer.cpu_hours == pytest.approx(3 / 180)
    assert first.reserved_answer.memory_gib_hours == pytest.approx(2.25 / 180)
    assert first.reserved_history.cpu_hours == pytest.approx(1.25 / 180)
    assert first.reserved_history.memory_gib_hours == pytest.approx(1.375 / 180)
    # 3,000 predictions in the same time, with two more pods.
    assert peak.reserved_cpu_hours.median == pytest.approx(4.75 / 540)
    assert peak.reserved_memory_gib_hours.median == pytest.approx(4.375 / 540)


def test_what_is_used_has_the_pods_and_the_store() -> None:
    [first, *_] = built(a_source()).cases[0].rounds
    # Two pods with 5 seconds each, 8 of Feast and 1 of Redis.
    assert first.used_answer.cpu_hours == pytest.approx(19 / 3600)
    # 200 MiB in each pod, 300 in Feast and 20 in Redis, for 1/180 of an hour.
    assert first.used_answer.memory_gib_hours == pytest.approx(720 / 1024 / 180)
    assert first.used_history is None


def test_pods_that_scaling_adds_count_only_for_their_time() -> None:
    content = a_source()
    run_of(content, "normal")["pod_counts"] = [2, 2, 3, 3]
    [first, *_] = built(content).cases[0].rounds
    assert first.average_pods == 2.5
    assert first.reserved_answer.cpu_hours == pytest.approx(3.125 / 180)


def test_failed_predictions_make_the_others_cost_more() -> None:
    content = a_source()
    run_of(content, "normal").update(predictions=800, failures={"timeout": 200})
    first, second, _ = built(content).cases[0].rounds
    assert (first.failures, first.is_within_limits, second.is_within_limits) == (200, False, True)
    assert first.reserved_answer.cpu_hours == pytest.approx(3 / 180 / 0.8)


def test_every_round_is_kept_with_its_spread() -> None:
    content = a_source()
    for number, seconds in ((1, 8.0), (2, 11.0), (3, 26.0)):
        services = run_of(content, "normal", number)["services"]
        run_of(content, "normal", number)["services"] = {
            **services,
            "feast": {"cpu_seconds": seconds, "peak_memory_mb": 300.0},
        }
    normal, _ = built(content).cases
    assert [one.round for one in normal.rounds] == [1, 2, 3]
    spread = normal.used_answer_cpu_hours
    assert (spread.lowest, spread.median, spread.highest) == pytest.approx(
        (19 / 3600, 22 / 3600, 37 / 3600)
    )


def test_an_event_has_no_resources() -> None:
    assert [case.case for case in built(a_source()).cases] == ["normal", "peak"]


def test_reservations_are_beside_the_most_that_was_used() -> None:
    content = a_source()
    run_of(content, "peak", 2)["services"] = {
        "feast": {"cpu_seconds": 30.0, "peak_memory_mb": 512.0},
        "redis": {"cpu_seconds": 1.0, "peak_memory_mb": 20.0},
    }
    run_of(content, "peak", 3)["pods"] = [
        {"answered": 0, "cpu_seconds": 0.0, "peak_memory_mb": 10.0},
        {"answered": 9, "cpu_seconds": 10.0, "peak_memory_mb": 256.0},
    ]
    found = built(content).reservations
    assert {name: one.origin for name, one in found.items()} == {
        "api": "chart",
        **dict.fromkeys(("feast", "redis", "redpanda", "updater"), "premise"),
    }
    feast, pod = found["feast"], found["api"]
    assert feast.most_used is not None
    assert (feast.reserved.cpus, feast.reserved.memory_gib) == (2, 1)
    assert (feast.most_used.cpus, feast.most_used.memory_gib) == (1.5, 0.5)
    # Of one pod, and not of all of them.
    assert pod.most_used is not None
    assert (pod.reserved.cpus, pod.reserved.memory_gib) == (0.25, 0.375)
    assert (pod.most_used.cpus, pod.most_used.memory_gib) == (0.5, 0.25)
    assert found["redpanda"].most_used is None
    assert found["updater"].most_used is None


def test_a_normal_load_that_does_not_reserve_more_needs_a_reason() -> None:
    assert built(a_source()).normal_reserves_more
    content = a_source()
    # One round is enough. So few answers at the peak make each one expensive.
    run_of(content, "peak", 2).update(predictions=500, failures={"timeout": 2500})
    for reason in (None, " "):
        with pytest.raises(ValueError, match="do not reserve more at the normal load"):
            built(content, reason)
    report = built(content, "The service was full")
    assert (report.normal_reserves_more, report.explanation) == (False, "The service was full")


def test_the_normal_load_has_to_reserve_more_of_both() -> None:
    content = a_source()
    # 4.75 / 1.15 is under the 4.25 CPUs of the normal load, and 4.375 / 1.15 is over its 3.625 GiB.
    run_of(content, "peak", 2).update(predictions=1150, failures={"timeout": 1850})
    assert not built(content, "Only the memory").normal_reserves_more


def without_answers(content: dict[str, Any]) -> None:
    times = dict.fromkeys(("p50_ms", "p95_ms", "p99_ms", "longest_ms"))
    run_of(content, "normal").update(predictions=0, failures={"timeout": 1000}, **times)


def with_a_busy_round(content: dict[str, Any]) -> None:
    content["rounds"][1]["before"]["machine_cpus"] = 12.0


def with_a_busy_moment(content: dict[str, Any]) -> None:
    content["rounds"][1]["during_machine_cpus"] = [12.0]


def with_a_fixed_peak(content: dict[str, Any]) -> None:
    content["settings"]["cases"][2] = {**PEAK, "pods": 4}


def without_redis(content: dict[str, Any]) -> None:
    del content["around"]["redis"]
    for run in content["runs"]:
        run["services"] = {name: use for name, use in run["services"].items() if name != "redis"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (without_answers, "normal answered nothing in round 1"),
        (with_a_busy_round, "busy in round 2"),
        (with_a_busy_moment, "busy in round 2"),
        (without_redis, "needs the use of feast and redis"),
        (with_a_fixed_peak, "automatic scaling at 150"),
    ],
)
def test_a_load_test_that_says_nothing_is_refused(
    change: Callable[[dict[str, Any]], None], message: str
) -> None:
    content = a_source()
    change(content)
    with pytest.raises(ValueError, match=message):
        built(content)


def test_the_command_writes_a_file_that_can_be_read_again(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source, output = tmp_path / "cluster.json", tmp_path / "resources.json"
    arguments = ["--source", str(source), "--output", str(output)]
    assert main(arguments) == 1
    assert not output.exists()
    source.write_text(json.dumps(a_source()), encoding="utf-8")
    assert main(arguments) == 0
    report = ResourceReport.model_validate_json(output.read_bytes())
    assert report == built(a_source())
    text = capsys.readouterr().out
    assert "normal: 0.02361 CPU hours reserved, and 0.00528 used" in text
    assert "feast, premise: 2 CPUs, 1 GiB. Used: 0.40 CPUs, 0.29 GiB" in text
    assert "updater, premise: 0.25 CPUs, 0.375 GiB. Used: not measured" in text


def test_the_measurements_are_never_replaced(tmp_path: Path) -> None:
    source = tmp_path / "cluster.json"
    source.write_text(json.dumps(a_source()), encoding="utf-8")
    before = source.read_bytes()
    with pytest.raises(SystemExit):
        main(["--source", str(source), "--output", str(tmp_path / "." / "cluster.json")])
    assert source.read_bytes() == before


def test_a_refused_result_leaves_the_older_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    content = a_source()
    with_a_busy_round(content)
    source, output = tmp_path / "cluster.json", tmp_path / "resources.json"
    source.write_text(json.dumps(content), encoding="utf-8")
    output.write_text("older", encoding="utf-8")
    assert main(["--source", str(source), "--output", str(output)]) == 1
    assert output.read_text(encoding="utf-8") == "older"
    assert "busy in round 2" in capsys.readouterr().err
