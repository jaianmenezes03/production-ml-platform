"""The load test of the cluster, without a cluster. The real one is `tools/benchmark_cluster.py`."""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from training_data import synthetic_transactions

import benchmark_cluster
import cluster
from cluster_report import (
    EVENTS,
    PHASES,
    REJECTIONS,
    TIMEOUTS,
    Answer,
    Limits,
    Pod,
    Report,
    Settings,
    count,
    in_window,
    phase_of,
    problems,
    read_answers,
    times_of,
)
from fraud_platform.serving.contract import ErrorCode, parse_request

LIMITS = Limits(p95_ms=50, p99_ms=100, timeout_ms=500, failed=0.001, failed_after_kill=0.01)
HEADER = (
    "metric_name,timestamp,metric_value,check,error,error_code,expected_response,group,method,"
    "name,proto,scenario,service,status,subproto,tls_version,url,extra_tags,metadata"
)


def a_line(metric: str, time: int, value: float, tags: str = "") -> str:
    return f"{metric},{time},{value:f},,,,,,,,,load,,,,,,{tags},"


def test_settings_have_the_limits_and_the_load_of_the_decision() -> None:
    settings = benchmark_cluster.read_settings(benchmark_cluster.SETTINGS)
    assert settings.limits == LIMITS
    assert (settings.load.normal_per_second, settings.load.peak_per_second) == (50, 150)
    assert settings.replacement.window_seconds == 60
    assert settings.cases["one-pod"] == {"replicas": 1, "autoscaling": {"enabled": False}}
    assert settings.cases["more-pods"]["replicas"] > 1


def test_settings_that_would_measure_the_client_are_refused() -> None:
    content = benchmark_cluster.read_settings(benchmark_cluster.SETTINGS).model_dump()
    with pytest.raises(ValidationError, match="too few requests at once"):
        Settings.model_validate(content | {"client": {"cpus": 2.0, "requests": 74}})
    replacement = content["replacement"] | {"case": "other"}
    with pytest.raises(ValidationError, match="needs one of the cases"):
        Settings.model_validate(content | {"replacement": replacement})


def test_answers_come_from_the_file_of_the_client() -> None:
    lines = [
        HEADER,
        a_line("http_req_duration", 1000, 7),
        a_line("answer_ms", 1000, 12.5, "outcome=ok"),
        a_line("answer_ms", 1600, 500, "outcome=network_1050"),
        a_line("dropped_iterations", 1700, 2),
        a_line("dropped_iterations", 1800, 1),
    ]
    answers, dropped = read_answers(lines)
    assert answers == [Answer(1000, 12.5, "ok"), Answer(1600, 500, "network_1050")]
    assert answers[0].start == 987.5
    assert dropped == 3


def test_every_failure_is_counted_once_and_by_its_kind() -> None:
    codes = ["network_1050", "prediction_late", "caller_limit", "service_full", "connections_busy"]
    codes += ["store_unavailable", "network_1212", "network_1212", "http_502"]
    counts = count([Answer(0, 1, code) for code in ["ok", *codes]], dropped=4)
    assert (counts.requests, counts.predictions, counts.dropped) == (14, 1, 4)
    assert (counts.timeouts, counts.rejections, counts.errors) == (2, 3, 4)
    assert counts.codes["network_1212"] == 2
    assert "ok" not in counts.codes
    assert counts.failed == 13 / 14


def test_codes_of_the_service_that_have_a_kind_exist() -> None:
    known = {code.value for code in ErrorCode} | {"network_1050"}
    assert known >= REJECTIONS | TIMEOUTS


def test_a_failure_is_never_inside_a_limit() -> None:
    answers = [Answer(0, float(time), "ok") for time in (10, 50, 51, 100, 101)]
    # Refused at once, so it would be the fastest of all.
    answers.append(Answer(0, 1, "network_1212"))
    times = times_of(answers, 10, LIMITS)
    assert times is not None
    assert (times.within_p95_limit, times.within_p99_limit) == (0.2, 0.4)
    assert times.p50_ms == 51
    assert times_of(answers[-1:], 1, LIMITS) is None


def test_window_has_the_requests_that_the_replacement_could_reach() -> None:
    def ids(*answers: Answer) -> list[float]:
        return [answer.end for answer in in_window(answers, 1000, 2)]

    # The second was waiting when it started, and the fourth was sent before the end.
    found = ids(
        Answer(999, 10, "ok"),
        Answer(1000, 10, "ok"),
        Answer(2000, 10, "ok"),
        Answer(3010, 11, "ok"),
        Answer(3010, 10, "ok"),
    )
    assert found == [1000, 2000, 3010]


def test_phase_has_what_each_prediction_needed() -> None:
    answers = [Answer(0, 10, "ok")] * 500 + [Answer(0, 10, "service_full")] * 500
    pods = [Pod(predictions=250, per_second=25, cpu_seconds=2, peak_memory_mb=300)] * 2
    phase = phase_of("peak", answers, 0, pods, 10, LIMITS)
    assert phase.per_second == 50
    assert phase.cpu_seconds_per_1000 == 8
    assert phase.memory_mb_seconds_per_1000 == 12000
    with pytest.raises(ValidationError, match="fewer predictions than the client"):
        phase_of("peak", answers, 0, pods[:1], 10, LIMITS)


def test_phase_without_any_prediction_has_no_times() -> None:
    pod = Pod(predictions=0, per_second=0, cpu_seconds=1, peak_memory_mb=300)
    phase = phase_of("peak", [Answer(0, 1, "network_1212")], 0, [pod], 10, LIMITS)
    assert (phase.times, phase.cpu_seconds_per_1000, phase.memory_mb_seconds_per_1000) == (
        None,
        None,
        None,
    )


def some_counts(requests: int, failed: int = 0) -> dict[str, Any]:
    answers = [Answer(0, 10, "ok")] * (requests - failed)
    return count([*answers, *[Answer(0, 10, "network_1212")] * failed]).model_dump()


def a_report() -> dict[str, Any]:
    settings = benchmark_cluster.read_settings(benchmark_cluster.SETTINGS)

    def phases(is_late: bool) -> list[dict[str, Any]]:
        found = []
        for name in PHASES:
            per_second, seconds = settings.load.of(name)
            time = 200.0 if is_late and name != "normal" else 20.0
            answers = [Answer(0, time, "ok")] * (per_second * seconds)
            pod = Pod(
                predictions=len(answers), per_second=per_second, cpu_seconds=9, peak_memory_mb=300
            )
            phase = phase_of(name, answers, 0, [pod], seconds, settings.limits)
            found.append(phase.model_dump())
        return found

    return {
        "format": 1,
        "level": "cluster",
        "commit": "a" * 40,
        "image": f"sha256:{'b' * 64}",
        "model_digest": "c" * 64,
        "client": f"grafana/k6:1@sha256:{'d' * 64}",
        "split": "validation",
        "rows": 900,
        "resources": {"limits": {"cpu": "1", "memory": "512Mi"}},
        "settings": settings.model_dump(),
        "runs": [
            {"case": case, "round": number, "phases": phases(case == "one-pod")}
            for number in (1, 2, 3)
            for case in settings.cases
        ],
        "replacements": [
            {"event": event, "round": number, "seconds": 20.0, "counts": some_counts(3000)}
            for number in (1, 2, 3)
            for event in EVENTS
        ],
    }


def test_report_is_the_same_after_the_file() -> None:
    report = Report.model_validate(a_report())
    assert Report.model_validate_json(report.model_dump_json()) == report
    assert problems(report) == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda content: content["runs"].pop(), "one run in every round"),
        (lambda content: content["runs"].append(content["runs"][0]), "one run in every round"),
        (lambda content: content["replacements"].pop(), "one run in every round"),
        (lambda content: content["runs"][0]["phases"].pop(), "every phase in order"),
        (lambda content: content["replacements"][0].update(seconds=61.0), "inside its window"),
        (
            lambda content: content["replacements"][0].update(counts=some_counts(2969)),
            "fewer requests than the load",
        ),
        (
            lambda content: content["runs"][0]["phases"][0].update(counts=some_counts(2969)),
            "fewer requests than the load",
        ),
        (
            lambda content: content["replacements"][0]["counts"].update(errors=1),
            "not the ones of the failures",
        ),
        (
            lambda content: content["replacements"][0]["counts"].update(dropped=1),
            "do not add up",
        ),
        (lambda content: content["settings"]["load"].update(rounds=2), "greater than or equal"),
        (lambda content: content.update(more=1), "Extra inputs"),
    ],
)
def test_incomplete_report_is_refused(
    change: Callable[[dict[str, Any]], object], message: str
) -> None:
    content = a_report()
    change(content)
    with pytest.raises(ValidationError, match=message):
        Report.model_validate(content)


@pytest.mark.parametrize(("event", "allowed"), [("update", 3), ("removal", 3), ("kill", 30)])
def test_replacement_has_the_limit_of_its_kind(event: str, allowed: int) -> None:
    content = a_report()
    place = next(run for run in content["replacements"] if run["event"] == event)
    place["counts"] = some_counts(3000, allowed)
    assert problems(Report.model_validate(content)) == []
    place["counts"] = some_counts(3000, allowed + 1)
    (problem,) = problems(Report.model_validate(content))
    assert f"in the {event} of round 1" in problem


def test_scaling_has_to_hold_and_one_pod_has_to_fail() -> None:
    content = a_report()
    late, good = (content["runs"][at]["phases"] for at in (0, 2))
    assert [content["runs"][at]["case"] for at in (0, 2)] == ["one-pod", "scaling"]
    content["runs"][0]["phases"], content["runs"][2]["phases"] = good, late
    assert problems(Report.model_validate(content)) == [
        "one-pod held the peak in round 1",
        "scaling failed the limits of the peak load in round 1",
    ]


def test_requests_are_the_last_transaction_of_each_card() -> None:
    transactions = synthetic_transactions()
    bodies = benchmark_cluster.requests_of(transactions)
    last = transactions.groupby("card_id")["trans_num"].last()
    assert {body["card_id"]: body["transaction_id"] for body in bodies} == last.to_dict()
    for body in bodies:
        # As the service reads it, after JSON.
        parse_request(json.dumps(body).encode())


def test_usage_comes_from_the_files_of_the_control_group() -> None:
    text = "usage_usec 2500000\nuser_usec 2000000\nsystem_usec 500000\n314572800\n"
    assert benchmark_cluster.parse_usage(text) == (2.5, 300.0)


def test_only_predictions_that_were_answered_are_counted_in_a_log() -> None:
    lines = [
        {"message": "The model is ready"},
        {"route": "/v1/predictions", "status": 200},
        {"route": "/v1/predictions", "status": 503},
        {"route": "/readyz", "status": 200},
    ]
    log = "\n".join(json.dumps(line) for line in lines)
    assert benchmark_cluster.predictions_in(log) == 1


def test_key_of_the_load_is_not_in_the_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: dict[str, Any] = {}

    def run(
        command: list[str], env: dict[str, str], **_: object
    ) -> subprocess.CompletedProcess[str]:
        seen.update(command=command, environment=env)
        line = a_line("answer_ms", 1000, 5, "outcome=ok")
        (tmp_path / "answers.csv").write_text(f"{HEADER}\n{line}\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", run)
    settings = benchmark_cluster.read_settings(benchmark_cluster.SETTINGS)
    key = "k" * 32
    answers, dropped = benchmark_cluster.Client(settings, tmp_path, key).send(50, 60)
    assert (len(answers), dropped) == (1, 0)
    assert seen["environment"]["LOAD_KEY"] == key
    assert "LOAD_KEY" in seen["command"]
    assert not any(key in argument for argument in seen["command"])
    assert cluster.read_versions()["k6"] in seen["command"]


def test_official_result_needs_committed_changes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cluster, "run", lambda *_, **__: " M tools/cluster.py")
    assert benchmark_cluster.main(["package", "a" * 64]) == 1
    assert "Commit first" in capsys.readouterr().err
