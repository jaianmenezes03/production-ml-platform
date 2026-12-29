"""The tools that compare the ways to run the model, and the result that is committed."""

import json
import math
import os
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import yaml
from pydantic import ValidationError
from small_package import write_small_package
from training_data import synthetic_transactions

import benchmark_model
import benchmark_worker
import machine_load
from benchmark_model import joined
from benchmark_report import Background, Report, Run, best_threads, onnx_goes_on, savings
from fraud_platform.features.model_inputs import build_model_inputs
from fraud_platform.registry.package import ModelPackage, read_package
from fraud_platform.serving.prediction import THREADS, NativeXGBoost
from machine_load import LoadSampler, background_load, container_cpus, processor_times
from onnx_trees import OnnxTrees, to_onnx

# They train a model and run it for a while.
pytestmark = pytest.mark.slow

ROOT = Path(__file__).parents[2]
COMMITTED = ROOT / "benchmarks" / "model.json"
# Made before the pod had its limits, and only to compare.
MORE_CPUS = ROOT / "benchmarks" / "model-2-cpus.json"


@pytest.fixture(scope="module")
def package(tmp_path_factory: pytest.TempPathFactory) -> ModelPackage:
    folder = tmp_path_factory.mktemp("package") / "small"
    return read_package(folder, write_small_package(folder))


@pytest.fixture(scope="module")
def rows() -> pd.DataFrame:
    return build_model_inputs(synthetic_transactions()).tail(300).reset_index(drop=True)


@pytest.mark.parametrize("threads", [1, 2])
@pytest.mark.parametrize("runtime", ["xgboost", "onnx"])
def test_faster_versions_have_the_scores_of_the_saved_model(
    package: ModelPackage, rows: pd.DataFrame, runtime: str, threads: int
) -> None:
    found = benchmark_worker.parity(package, runtime, rows, threads)
    assert (found["runtime"], found["threads"]) == (runtime, threads)
    assert found["rows"] == found["exact_rows"] > 340
    assert (found["different_decisions"], found["largest_difference"]) == (0, 0.0)


def test_parity_finds_a_version_with_other_scores(
    package: ModelPackage, rows: pd.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    right = NativeXGBoost.score
    monkeypatch.setattr(NativeXGBoost, "score", lambda *given: 1 - right(*given))
    found = benchmark_worker.parity(package, "xgboost", rows)
    assert found["exact_rows"] < found["rows"]
    assert found["different_decisions"] > 0
    assert found["largest_difference"] > 0.5


def test_rows_are_the_same_after_the_file(
    package: ModelPackage, rows: pd.DataFrame, tmp_path: Path
) -> None:
    benchmark_worker.save_rows(tmp_path / "rows.npz", rows)
    loaded = benchmark_worker.load_rows(tmp_path / "rows.npz", package.columns)
    pd.testing.assert_frame_equal(loaded, rows, check_exact=True)


@pytest.mark.parametrize("first", [0, 1])
def test_extremes_have_every_category_and_missing_numbers(rows: pd.DataFrame, first: int) -> None:
    # A part of the split does not start at zero.
    found = benchmark_worker.extremes(rows.iloc[[first]])
    assert found["category"].nunique() == 14
    assert found["card_amount_mean_1h"].isna().any()
    assert found["amt"].max() == 1e300
    assert found.dtypes.equals(rows.dtypes)


@pytest.mark.parametrize("runtime", ["saved", "xgboost", "onnx"])
def test_measure_counts_what_every_client_did(
    package: ModelPackage, rows: pd.DataFrame, runtime: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    predictor = benchmark_worker.candidate(package, runtime, 1)
    asked = []
    original = predictor.score

    def score(features: pd.DataFrame) -> float:
        asked.append(features.index)
        return original(features)

    monkeypatch.setattr(predictor, "score", score)
    singles = [rows.iloc[[number]].reset_index(drop=True) for number in range(20)]
    found = benchmark_worker.measure(predictor, singles, clients=2, seconds=0.2)
    assert found["predictions"] == len(asked) - 2 * benchmark_worker.WARM_UPS > 0
    assert found["seconds"] >= 0.2
    assert found["per_second"] == pytest.approx(found["predictions"] / found["seconds"])
    assert 0 < found["p50_ms"] <= found["p95_ms"] <= found["p99_ms"]


def test_failed_prediction_stops_the_measure(package: ModelPackage, rows: pd.DataFrame) -> None:
    predictor = benchmark_worker.candidate(package, "xgboost", 1)
    with pytest.raises(RuntimeError, match="could not start"):
        benchmark_worker.measure(predictor, [rows.head(2)] * 2, clients=2, seconds=0.1)
    with pytest.raises(ValueError, match="row of its own"):
        benchmark_worker.measure(predictor, [rows.head(1)], clients=2, seconds=0.1)


def model_json(package: ModelPackage) -> dict[str, Any]:
    content: dict[str, Any] = json.loads(
        bytes(package.model.estimator.estimator[-1].get_booster().save_raw("json"))
    )
    return content


def test_trees_that_are_not_understood_are_refused(package: ModelPackage) -> None:
    content = model_json(package)
    content["learner"]["objective"]["name"] = "reg:squarederror"
    with pytest.raises(ValueError, match="binary:logistic"):
        to_onnx(json.dumps(content).encode())
    content = model_json(package)
    content["learner"]["gradient_booster"]["model"]["trees"][3]["split_type"][0] = 1
    with pytest.raises(ValueError, match="by category"):
        to_onnx(json.dumps(content).encode())


def test_onnx_uses_its_own_trees(package: ModelPackage, monkeypatch: pytest.MonkeyPatch) -> None:
    trees = OnnxTrees(package)
    monkeypatch.setattr(trees, "trees", None)
    row = np.zeros((1, 30))
    assert 0 < trees.uncalibrated(row)[0] < 1


def test_parts_of_the_parity_are_joined() -> None:
    parts = [
        {
            "runtime": "onnx",
            "threads": 2,
            "rows": 5,
            "different_decisions": wrong,
            "exact_rows": 2,
            "largest_difference": largest,
        }
        for wrong, largest in ((1, 0.5), (2, 0.25))
    ]
    assert joined(parts) == {
        "runtime": "onnx",
        "threads": 2,
        "rows": 10,
        "different_decisions": 3,
        "exact_rows": 4,
        "largest_difference": 0.5,
    }


def a_run(runtime: str, threads: int | None, number: int, cost: float) -> dict[str, Any]:
    return {
        "runtime": runtime,
        "threads": threads,
        "clients": 1,
        "round": number,
        "predictions": 100,
        "seconds": 1.0,
        "per_second": 100.0,
        "p50_ms": 1.0,
        "p95_ms": 2.0,
        "p99_ms": 3.0,
        "cpu_seconds_per_prediction": cost,
        "cpus_used": 1.0,
        "peak_memory_mb": 200.0,
    }


def a_load(number: int, during: float = 2.0) -> dict[str, Any]:
    quiet = {"container_cpus": {"redis": 0.1}, "machine_cpus": 1.0, "of_cpus": 12}
    return {
        "round": number,
        "waited_seconds": 0.0,
        "before": quiet,
        "during_machine_cpus": [1.0, during],
        "after": quiet,
    }


def a_report(onnx: tuple[float, float, float] = (0.8, 0.7, 0.6)) -> dict[str, Any]:
    parity = {"rows": 9, "different_decisions": 0, "exact_rows": 9, "largest_difference": 0.0}
    runs = [a_run("xgboost", 1, number, 1.0) for number in (1, 2, 3)]
    # Cheap once, but worse as a whole.
    runs += [a_run("xgboost", 2, number, cost) for number, cost in enumerate((0.1, 3.0, 3.0), 1)]
    runs += [a_run("onnx", 1, number, cost) for number, cost in enumerate(onnx, 1)]
    return {
        "format": 2,
        "level": "model",
        "commit": "a" * 40,
        "image": f"sha256:{'b' * 64}",
        "model_digest": "c" * 64,
        "machine": {
            "processor": "one",
            "system": "Linux",
            "docker": "29",
            "docker_cpus": 4,
            "docker_memory_mb": 8000.0,
        },
        "limits": {"cpus": 2.0, "memory_mb": 1024},
        "load": {
            "split": "validation",
            "rows": 10,
            "seconds_per_run": 1.0,
            "rounds": 3,
            "sample_seconds": 5.0,
        },
        "rounds": [a_load(number) for number in (1, 2, 3)],
        "discarded": [{**a_load(2, during=9.0), "reason": "during"}],
        "parity": [
            {"runtime": name, "threads": threads, **parity}
            for name, threads in (("xgboost", 1), ("xgboost", 2), ("onnx", 1))
        ],
        "runs": runs,
    }


def test_onnx_goes_on_only_if_it_saves_enough_in_every_run() -> None:
    report = Report.model_validate(a_report())
    assert best_threads(report.runs, "xgboost") == 1
    assert savings(report) == pytest.approx([0.2, 0.3, 0.4])
    assert onnx_goes_on(Report.model_validate(a_report(onnx=(0.79, 0.7, 0.6))))
    assert not onnx_goes_on(Report.model_validate(a_report(onnx=(0.81, 0.1, 0.1))))


@pytest.mark.parametrize(("cost", "threads"), [(0.985, 1), (0.951, 1), (0.949, 2), (1.5, 1)])
def test_more_threads_have_to_save_enough(cost: float, threads: int) -> None:
    content = a_report()
    content["runs"] = [
        {**run, "threads": number, "cpu_seconds_per_prediction": 0.001 * times}
        for run in content["runs"]
        if run["runtime"] == "xgboost" and run["threads"] == 1
        for number, times in ((2, cost), (1, 1.0))
    ]
    runs = [Run.model_validate(run) for run in content["runs"]]
    assert best_threads(runs, "xgboost") == threads


def test_onnx_that_was_not_timed_does_not_go_on() -> None:
    content = a_report()
    content["parity"][2]["different_decisions"] = 1
    with pytest.raises(ValidationError, match="is not timed"):
        Report.model_validate(content)
    # The parity of another number of threads is not enough.
    content["parity"].append({**content["parity"][0], "runtime": "onnx", "threads": 2})
    with pytest.raises(ValidationError, match="is not timed"):
        Report.model_validate(content)
    content["runs"] = content["runs"][:6]
    assert not onnx_goes_on(Report.model_validate(content))


def test_report_says_if_the_machine_was_quiet() -> None:
    content = a_report()
    assert Report.model_validate(content).is_quiet
    content["rounds"][1] = a_load(2, during=9.0)
    assert not Report.model_validate(content).is_quiet


def test_incomplete_report_is_refused() -> None:
    changes: tuple[tuple[Callable[[dict[str, Any]], object], str], ...] = (
        (lambda content: content["runs"].pop(), "in every round"),
        (lambda content: content["runs"].append(content["runs"][0]), "in every round"),
        (lambda content: content["parity"].pop(), "is not timed"),
        (lambda content: content["parity"].append(content["parity"][0]), "more than once"),
        (lambda content: content["rounds"].pop(), "for every round"),
        (lambda content: content.update(discarded=None), "for every round"),
        (lambda content: content["load"].update(sample_seconds=None), "for every round"),
        (lambda content: content["discarded"][0].update(reason="after"), "without a reason"),
        (lambda content: content["discarded"][0].update(a_load(2)), "without a reason"),
        (lambda content: content.update(discarded=content["discarded"] * 4), "Too many"),
        (lambda content: content["load"].update(rounds=2), "greater than or equal to 3"),
        (lambda content: content.update(more=1), "Extra inputs"),
        (lambda content: content["runs"][0].update(p95_ms=math.nan), "finite number"),
        (lambda content: content["parity"][0].update(largest_difference=2e-6), "is not timed"),
    )
    for change, message in changes:
        content = a_report()
        change(content)
        with pytest.raises(ValidationError, match=message):
            Report.model_validate(content)


def test_load_of_a_container_is_its_average_in_cpus() -> None:
    samples = [
        '{"Name":"kind","CPUPerc":"150.00%"}\n{"Name":"redis","CPUPerc":"1.00%"}\n',
        '{"Name":"kind","CPUPerc":"50.00%"}\n',
    ]
    assert container_cpus(samples) == pytest.approx({"kind": 1.0, "redis": 0.005})


def test_reading_of_docker_that_fails_is_made_again(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    line = '{"Name":"redis","CPUPerc":"50.00%"}'
    codes = iter([1, 0, 0, 1, 1, 0])
    original = subprocess.run

    def run(
        _: object, capture_output: bool, text: bool, encoding: str, timeout: int, check: bool
    ) -> object:
        code = f"import sys; print('{line}'); sys.exit('engine is busy' if {next(codes)} else 0)"
        return original(
            [sys.executable, "-c", code],
            capture_output=capture_output,
            text=text,
            encoding=encoding,
            timeout=timeout,
            check=check,
        )

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(machine_load, "PAUSE_SECONDS", 0.0)
    # What a failed reading wrote never counts.
    assert background_load()["container_cpus"] == {"redis": 0.5}
    assert capsys.readouterr().err.count("engine is busy") == 3
    codes = iter([1] * machine_load.TRIES)
    with pytest.raises(RuntimeError, match="engine is busy"):
        background_load()


def test_processors_were_idle_for_part_of_the_time() -> None:
    idle, total = processor_times()
    assert 0 < idle < total


@pytest.mark.parametrize(
    ("containers", "machine", "processors", "is_quiet"),
    [
        ({"a": 0.25, "b": 0.25}, 3.0, 12, True),
        ({"a": 0.25, "b": 0.26}, 1.0, 12, False),
        ({}, 3.01, 12, False),
        # A small machine that is full.
        ({}, 2.0, 2, False),
    ],
)
def test_quiet_machine_has_most_of_its_processors_free(
    containers: dict[str, float], machine: float, processors: int, is_quiet: bool
) -> None:
    found = Background(container_cpus=containers, machine_cpus=machine, of_cpus=processors)
    assert found.is_quiet == is_quiet


def test_sampler_reads_the_load_until_the_end() -> None:
    with LoadSampler(0.05) as sampler:
        time.sleep(0.3)
    count = len(sampler.samples)
    assert count >= 2
    assert all(0 <= sample <= (os.cpu_count() or 1) for sample in sampler.samples)
    time.sleep(0.15)
    assert len(sampler.samples) == count


QUIET = {"container_cpus": {"redis": 0.1}, "machine_cpus": 1.0, "of_cpus": 12}
BUSY = {**QUIET, "machine_cpus": 3.5}
Try = tuple[list[float], dict[str, Any]]


class Rounds:
    """Runs `timed` with one load for each try, given as the samples during it and the one after."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, tries: list[Try]) -> None:
        self.tries = iter(tries)
        self.asked = 0
        self.after: dict[str, Any] | None = None
        rounds = self

        class Sampler:
            def __init__(self, _: float) -> None:
                self.samples, rounds.after = next(rounds.tries)

            def __enter__(self) -> "Sampler":
                return self

            def __exit__(self, *_: object) -> None:
                pass

        monkeypatch.setattr(benchmark_model, "LoadSampler", Sampler)
        monkeypatch.setattr(benchmark_model, "background_load", self.load)
        monkeypatch.setattr(benchmark_model, "idle_container", lambda *_: nullcontext("one"))
        monkeypatch.setattr(benchmark_model, "run_round", self.run_round)

    def load(self) -> dict[str, Any]:
        # The one after a try, and then a quiet one before the next.
        found, self.after = self.after or QUIET, None
        return found

    def run_round(
        self,
        _container: str,
        _rows: Path,
        cases: list[dict[str, Any]],
        _seconds: float,
        is_over: Callable[[], bool],
    ) -> list[dict[str, Any]]:
        self.asked += 1
        return [] if is_over() else [{**case, "predictions": self.asked} for case in cases]

    def run(self, is_draft: bool = False) -> benchmark_model.Timed:
        versions: list[tuple[str, int | None]] = [("saved", None), ("onnx", 1)]
        return benchmark_model.timed("image", Path("rows"), versions, 1.0, 3, is_draft)


GOOD_TRY: Try = ([4.0, 1.0], QUIET)
PEAK_TRY: Try = ([1.0, 4.01, 1.0], QUIET)
BUSY_AFTER: Try = ([1.0], BUSY)


def test_round_with_too_much_load_is_made_again(monkeypatch: pytest.MonkeyPatch) -> None:
    tries = [GOOD_TRY, PEAK_TRY, BUSY_AFTER, GOOD_TRY, GOOD_TRY]
    rounds = Rounds(monkeypatch, tries)
    found = rounds.run()
    assert [(load.round, load.reason) for load in found.discarded] == [(2, "during"), (2, "after")]
    assert found.discarded[0].during_machine_cpus == [1.0, 4.01, 1.0]
    assert [load.round for load in found.rounds] == [1, 2, 3]
    # Six cases in each round, only from the first, the fourth and the fifth try.
    assert [run["predictions"] for run in found.runs] == [1] * 6 + [4] * 6 + [5] * 6
    cases = [(run["runtime"], run["clients"]) for run in found.runs]
    assert cases[6:12] == cases[:6][::-1]
    assert [run["round"] for run in found.runs] == [1] * 6 + [2] * 6 + [3] * 6


@pytest.mark.parametrize(
    ("tries", "is_kept"),
    [
        ([*[PEAK_TRY] * 3, *[GOOD_TRY] * 3], True),
        ([PEAK_TRY] * 4, False),
        ([*[PEAK_TRY] * 3, GOOD_TRY, *[BUSY_AFTER] * 3, GOOD_TRY, GOOD_TRY], True),
        ([*[PEAK_TRY] * 3, GOOD_TRY, *[BUSY_AFTER] * 3, GOOD_TRY, PEAK_TRY], False),
    ],
)
def test_too_many_rounds_thrown_away_stop_it(
    monkeypatch: pytest.MonkeyPatch, tries: list[Try], is_kept: bool
) -> None:
    rounds = Rounds(monkeypatch, tries)
    if is_kept:
        assert len(rounds.run().rounds) == 3
    else:
        with pytest.raises(SystemExit, match="Too many rounds"):
            rounds.run()


def test_round_is_stopped_or_fails_as_a_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    original = subprocess.Popen
    code = "print(1)"

    def start(_: object, stdout: int, stderr: int, text: bool, encoding: str) -> object:
        command = [sys.executable, "-c", code]
        return original(command, stdout=stdout, stderr=stderr, text=text, encoding=encoding)

    monkeypatch.setattr(subprocess, "Popen", start)
    code = "import json; print(json.dumps([{'predictions': 3}]))"
    found = benchmark_model.run_round("one", Path("rows"), [], 1.0, lambda: False)
    assert found == [{"predictions": 3}]
    code = "raise SystemExit('broken')"
    with pytest.raises(SystemExit, match="broken"):
        benchmark_model.run_round("one", Path("rows"), [], 1.0, lambda: False)
    code = "import time; time.sleep(60)"
    stopped: list[tuple[str, ...]] = []
    monkeypatch.setattr(benchmark_model, "output_of", lambda *command: stopped.append(command))
    assert benchmark_model.run_round("one", Path("rows"), [], 1.0, lambda: True) == []
    assert stopped == [("docker", "kill", "one")]
    monkeypatch.setattr(benchmark_model, "ROUND_SECONDS", 0.0)
    with pytest.raises(SystemExit, match="did not end in time"):
        benchmark_model.run_round("one", Path("rows"), [], 1.0, lambda: False)


def test_draft_keeps_every_round(monkeypatch: pytest.MonkeyPatch) -> None:
    found = Rounds(monkeypatch, [PEAK_TRY, BUSY_AFTER, GOOD_TRY]).run(is_draft=True)
    assert (len(found.rounds), len(found.runs), found.discarded) == (3, 18, [])


def test_machine_that_never_gets_quiet_stops_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(benchmark_model, "background_load", lambda: BUSY)
    monkeypatch.setattr(benchmark_model, "QUIET_SECONDS", 0.05)
    monkeypatch.setattr(benchmark_model, "PAUSE_SECONDS", 0.02)
    with pytest.raises(SystemExit, match="was busy for"):
        benchmark_model.wait_until_quiet(is_draft=False)
    assert benchmark_model.wait_until_quiet(is_draft=True)[1].machine_cpus == 3.5


def test_committed_result_has_the_limits_of_a_pod() -> None:
    values = yaml.safe_load((ROOT / "deploy/fraud-api/values.yaml").read_text(encoding="utf-8"))
    pod = values["resources"]["limits"]
    limits = Report.model_validate_json(COMMITTED.read_bytes()).limits
    assert (limits.cpus, f"{limits.memory_mb}Mi") == (float(pod["cpu"]), pod["memory"])
    assert Report.model_validate_json(MORE_CPUS.read_bytes()).limits.cpus == 2


@pytest.mark.parametrize("result", [COMMITTED, MORE_CPUS], ids=["1 CPU", "2 CPUs"])
def test_committed_result_supports_what_the_service_does(result: Path) -> None:
    report = Report.model_validate_json(result.read_bytes())
    assert all(found.passes and found.rows > 277_859 for found in report.parity)
    assert best_threads(report.runs, "xgboost") == THREADS
    clients = {run.clients for run in report.runs if run.runtime == "saved"}
    assert {run.clients for run in report.runs} == clients
    assert report.is_quiet
