"""The answer about a benchmark of the model that was run again."""

import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_benchmarks import MORE_CPUS, a_load, a_report

import benchmark_model
import compare_benchmark
from benchmark_model import TARGET
from benchmark_report import Report
from compare_benchmark import cpu_shares, main

Content = dict[str, Any]


def again() -> Content:
    """Our result, as if another machine had made it."""
    content: Content = json.loads(TARGET.read_bytes())
    content["machine"]["processor"] = "another one"
    return content


def answer(content: Content, folder: Path) -> int:
    path = folder / "result.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    return main([str(path)])


def scale_cpu(content: Content, runtime: str, times: float, **only: int) -> None:
    for run in content["runs"]:
        if run["runtime"] == runtime and all(run[name] == value for name, value in only.items()):
            run["cpu_seconds_per_prediction"] *= times


def without(content: Content, key: str, **values: object) -> None:
    content[key] = [
        one for one in content[key] if any(one[name] != value for name, value in values.items())
    ]


def test_other_conditions_are_shown_and_agree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    content = again()
    content["commit"], content["model_digest"] = "a" * 40, "b" * 64
    content["limits"]["cpus"] = 1.5
    for run in content["runs"]:
        run["p50_ms"] *= 100
    assert answer(content, tmp_path) == 0
    shown = capsys.readouterr().out
    for expected in (
        "in ours, another one in yours",
        f"in ours, {'a' * 40} in yours",
        f"in ours, {'b' * 64} in yours",
        "limit of cpus: 1.0 in ours, 1.5 in yours",
        # The first is the median of our file, copied by hand.
        "xgboost, ours: 9.7% of the CPU of the saved model, 0.25 ms",
        "xgboost, yours: 9.7% of the CPU of the saved model, 25.36 ms",
        "It agrees",
    ):
        assert expected in shown
    assert "docker_cpus" not in shown


def test_result_with_two_cpus_agrees() -> None:
    assert main([str(MORE_CPUS)]) == 0


def test_share_is_of_the_saved_model_in_the_same_round() -> None:
    content = a_report()
    saved = [{**run, "runtime": "saved", "threads": None} for run in content["runs"][:3]]
    for run, cost in zip(saved, (2.0, 4.0, 5.0), strict=True):
        run["cpu_seconds_per_prediction"] = cost
    content["runs"] += saved
    shares = cpu_shares(Report.model_validate(content), "xgboost")
    assert shares == pytest.approx({(1, 1): 0.5, (1, 2): 0.25, (1, 3): 0.2})


def changed_decision(content: Content) -> None:
    # A version that fails is not timed, so its runs are not there either.
    content["parity"][0]["different_decisions"] = 1
    without(content, "runs", runtime="xgboost", threads=1)


def other_score(content: Content) -> None:
    content["parity"][0]["largest_difference"] = 2e-6
    without(content, "runs", runtime="xgboost", threads=1)


def not_compared(content: Content) -> None:
    without(content, "parity", runtime="xgboost", threads=1)
    without(content, "runs", runtime="xgboost", threads=1)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (changed_decision, "xgboost with threads=1 changed 1 decisions"),
        (other_score, "a score by 2.0e-06"),
        (not_compared, "xgboost with threads=1 was not compared"),
        (lambda content: content["parity"][3].update(rows=5), "on 5 rows and not on 277973"),
        (lambda content: scale_cpu(content, "xgboost", 10), "xgboost used 1"),
        # One round and one load are enough.
        (lambda content: scale_cpu(content, "onnx", 10, clients=4, round=2), "onnx used"),
        (lambda content: without(content, "runs", runtime="onnx"), "onnx was not timed"),
        (lambda content: without(content, "runs", runtime="saved"), "xgboost was not timed"),
        (lambda content: without(content, "runs", clients=4), "in every load"),
        (lambda content: content["rounds"].__setitem__(0, a_load(1, during=9.0)), "was busy"),
    ],
)
def test_result_that_does_not_agree_fails(
    change: Callable[[Content], None],
    problem: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    content = again()
    change(content)
    assert answer(content, tmp_path) == 1
    shown = capsys.readouterr().out
    assert problem in shown
    assert "It agrees" not in shown


@pytest.mark.parametrize(("share", "code"), [(0.49, 0), (0.51, 1)])
def test_limit_is_half_of_the_saved_model(share: float, code: int, tmp_path: Path) -> None:
    content = again()
    for run in content["runs"]:
        run["cpu_seconds_per_prediction"] = 1.0 if run["runtime"] == "saved" else share
    assert answer(content, tmp_path) == code


def test_result_that_cannot_be_compared_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path / "missing.json")]) == 1
    assert main([str(TARGET)]) == 1
    assert "nothing to compare" in capsys.readouterr().err
    timed_after_failing = again()
    timed_after_failing["parity"][0]["different_decisions"] = 1
    assert answer(timed_after_failing, tmp_path) == 1
    assert "is not timed" in capsys.readouterr().err


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """The committed result and the local one, and a benchmark that does not need Docker."""
    ours, local = tmp_path / "ours.json", tmp_path / "artifacts" / "local.json"
    ours.write_text("ours", encoding="utf-8")
    content = again()
    timed = SimpleNamespace(**{name: content[name] for name in ("runs", "rounds", "discarded")})
    replaced = {
        "TARGET": ours,
        "LOCAL": local,
        "build": lambda *_: content["image"],
        "write_rows": lambda *_: (tmp_path, tmp_path),
        "compared": lambda *_: content["parity"],
        "timed": lambda *_, **__: timed,
        "machine": lambda: content["machine"],
        "output_of": lambda *command: content["commit"] if "rev-parse" in command else "",
    }
    for name, value in replaced.items():
        monkeypatch.setattr(benchmark_model, name, value)
    return ours, local


def test_benchmark_leaves_the_committed_result_alone(files: tuple[Path, Path]) -> None:
    ours, local = files
    package = ["package", again()["model_digest"]]
    assert benchmark_model.main([*package, "--draft"]) == 0
    assert not local.exists()
    # The second one replaces the first.
    assert [benchmark_model.main(package) for _ in range(2)] == [0, 0]
    assert ours.read_text(encoding="utf-8") == "ours"
    assert main([str(local)]) == 0
    assert benchmark_model.main([*package, "--official"]) == 0
    assert ours.read_bytes() == local.read_bytes()


def test_default_is_the_local_result(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert benchmark_model.LOCAL.relative_to(benchmark_model.ROOT).parts[0] == "artifacts"
    monkeypatch.setattr(compare_benchmark, "LOCAL", tmp_path / "result.json")
    assert main([]) == 1
    assert answer(again(), tmp_path) == main([]) == 0
