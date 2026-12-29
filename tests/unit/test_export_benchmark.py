"""The file of the console with the benchmark of the model."""

import json
from pathlib import Path
from typing import Any

import pytest

from benchmark_model import TARGET
from benchmark_report import Report
from export_benchmark import OUTPUT, build_benchmark, main
from fraud_platform.registry.export import ExportRefusedError


def recorded() -> dict[str, Any]:
    report: dict[str, Any] = json.loads(TARGET.read_bytes())
    return report


def test_committed_benchmark_is_the_one_of_the_recorded_file(tmp_path: Path) -> None:
    output = tmp_path / "benchmark.json"
    assert main(["--output", str(output)]) == 0
    # As text, because Git can change the end of the lines.
    assert output.read_text(encoding="utf-8") == OUTPUT.read_text(encoding="utf-8")


def test_benchmark_has_the_numbers_of_every_round() -> None:
    benchmark = build_benchmark(Report.model_validate(recorded()))
    assert len(benchmark["cases"]) * benchmark["load"]["rounds"] == len(recorded()["runs"])
    [case] = [
        case
        for case in benchmark["cases"]
        if (case["runtime"], case["threads"], case["clients"]) == ("xgboost", 1, 1)
    ]
    # The three rounds of the file, copied by hand.
    assert case["p50_ms"] == pytest.approx(
        {"median": 0.2536, "lowest": 0.2511, "highest": 0.2561}, abs=5e-5
    )
    assert case["cpu_ms"] == pytest.approx(
        {"median": 0.2634, "lowest": 0.2611, "highest": 0.2654}, abs=5e-5
    )


def test_benchmark_is_of_the_champion() -> None:
    history = json.loads((OUTPUT.parent / "history.json").read_bytes())
    [champion] = [
        version
        for version in history["versions"]
        if version["version"] == history["champion"]["version"]
    ]
    assert json.loads(OUTPUT.read_bytes())["model_digest"] == champion["digest"]


def test_busy_machine_or_a_missing_version_is_refused() -> None:
    busy = recorded()
    busy["rounds"][0]["before"]["machine_cpus"] = 12.0
    with pytest.raises(ExportRefusedError, match="busy"):
        build_benchmark(Report.model_validate(busy))
    without_onnx = recorded()
    without_onnx["runs"] = [run for run in without_onnx["runs"] if run["runtime"] != "onnx"]
    with pytest.raises(ExportRefusedError, match="three versions"):
        build_benchmark(Report.model_validate(without_onnx))


@pytest.mark.parametrize("content", ["{}", '{"kind": "fraud-platform-history"}', "text"])
def test_file_of_another_command_stays_as_it_is(tmp_path: Path, content: str) -> None:
    output = tmp_path / "other.json"
    output.write_text(content, encoding="utf-8")
    assert main(["--output", str(output)]) == 1
    assert output.read_text(encoding="utf-8") == content


def test_damaged_benchmark_writes_nothing(tmp_path: Path) -> None:
    source = tmp_path / "model.json"
    source.write_text('{"format": 2}', encoding="utf-8")
    output = tmp_path / "benchmark.json"
    assert main(["--source", str(source), "--output", str(output)]) == 1
    assert not output.exists()
