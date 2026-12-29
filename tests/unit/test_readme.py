"""The README shows only numbers that are in the committed results."""

import json
import re
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).parents[2]
README = (REPOSITORY / "README.md").read_text(encoding="utf-8")
NUMBER = re.compile(r"(?<![\w.-])\d[\d,]*(?:\.\d+)?(?![\w-])")


def load(name: str) -> dict[str, Any]:
    content: dict[str, Any] = json.loads((REPOSITORY / name).read_bytes())
    return content


def section(title: str) -> str:
    """The text under a heading, until the next heading of any level."""
    [text] = re.findall(rf"^#+ {re.escape(title)}\n(.*?)(?=^#+ |\Z)", README, re.M | re.S)
    return str(text)


def rows(title: str) -> dict[str, list[str]]:
    lines = [line for line in section(title).splitlines() if line.startswith("|")][2:]
    cells = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]
    return {name: values for name, *values in cells}


def prose_numbers(title: str) -> list[str]:
    """Every number outside the tables and the addresses of links."""
    text = "\n".join(line for line in section(title).splitlines() if not line.startswith("|"))
    return NUMBER.findall(re.sub(r"\]\([^)]*\)", "]", text))


def runs() -> tuple[dict[str, Any], dict[str, Any]]:
    """The run of the champion, and the one of the candidate that was blocked."""
    history = load("frontend/src/evidence/history.json")
    by_id = {run["run_id"]: run for run in history["runs"]}
    [champion] = [
        item for item in history["versions"] if item["version"] == history["champion"]["version"]
    ]
    [blocked] = [item for item in history["attempts"] if item["report"]["result"] == "blocked"]
    return by_id[champion["run_id"]], by_id[blocked["candidate_run_id"]]


def test_first_lines_say_that_the_data_and_the_costs_are_simulated() -> None:
    first = README.partition("[![")[0]
    assert len(first.splitlines()) <= 5
    assert "**The transactions and the costs are simulated**" in first


def test_results_are_the_ones_of_the_champion_on_test() -> None:
    champion, _ = runs()
    test = champion["evaluations"]["test"]
    metric = test["metrics"]["pr_auc"]
    baseline = test["scenarios"][0]
    assert baseline["scenario"] == "baseline"
    assert champion["model"] == "xgboost"
    assert rows("Results") == {
        "PR-AUC, 95% interval": [
            f"{metric['estimate']:.3f} ({metric['lower']:.3f} to {metric['upper']:.3f})"
        ],
        "Simulated cost of the decisions": [f"{baseline['total_cost']:,.0f}"],
        "Simulated cost of approving everything": [f"{baseline['approve_all_cost']:,.0f}"],
    }
    assert champion["parameters"]["bootstrap.confidence"] == 0.95
    [size] = prose_numbers("Results")
    data = (REPOSITORY / "data/README.md").read_text(encoding="utf-8")
    assert f"**Size:** {size} transactions" in data


def test_benchmark_has_the_means_and_the_conditions_of_its_file() -> None:
    benchmark = load("benchmarks/model.json")
    shown = {}
    for name, runtime, threads in (
        ("Saved model, as in training", "saved", None),
        ("XGBoost called directly, used by the service", "xgboost", 1),
        ("ONNX Runtime, still under test in the API", "onnx", 1),
    ):
        measured = [
            run
            for run in benchmark["runs"]
            if (run["runtime"], run["threads"], run["clients"]) == (runtime, threads, 1)
        ]
        assert len(measured) == 3
        cpu, median, speed = (
            sum(run[field] for run in measured) / len(measured)
            for field in ("cpu_seconds_per_prediction", "p50_ms", "per_second")
        )
        shown[name] = [f"{cpu * 1000:.2f} ms", f"{median:.2f} ms", f"{speed:,.0f}"]
    assert rows("Serving the model") == shown
    [compared] = {item["rows"] for item in benchmark["parity"]}
    assert all(
        item["exact_rows"] == compared and item["different_decisions"] == 0
        for item in benchmark["parity"]
    )
    limits = benchmark["limits"]
    assert prose_numbers("Serving the model") == [
        f"{limits['cpus']:.0f}",
        str(limits["memory_mb"]),
        str(len(benchmark["rounds"])),
        f"{compared:,}",
    ]


def test_promotion_compares_the_costs_on_validation() -> None:
    champion, blocked = (
        run["evaluations"]["validation"]["scenarios"][0]["total_cost"] for run in runs()
    )
    assert "it costs almost six times as much on\nvalidation" in section("Model promotion")
    assert 5.5 < blocked / champion < 6
    assert prose_numbers("Model promotion") == []


def test_streaming_has_the_rows_of_the_validation_split() -> None:
    champion, _ = runs()
    count = f"{champion['evaluations']['validation']['rows']:,}"
    assert prose_numbers("Streaming features") == [count]
    # The rows that the replay compared are recorded in the decision about the store.
    decision = (REPOSITORY / "docs/adr/010-feast-feature-store.md").read_text(encoding="utf-8")
    assert f"The {count} rows of the validation split were exactly equal to the batch" in decision


def test_without_its_strongest_inputs_the_model_knows_nothing() -> None:
    assert "is close to knowing nothing" in section("What it does not prove")
    history = load("frontend/src/evidence/history.json")
    [run] = [item for item in history["runs"] if item["run_id"].startswith("392d673d")]
    assert run["model"] == "xgboost"
    assert run["evaluations"]["validation"]["metrics"]["pr_auc"]["estimate"] < 0.02


def test_parts_without_a_source_have_no_numbers() -> None:
    assert prose_numbers("What it does not prove") == []
    # The one here is the cut that ADR-004 refused.
    assert [n for n in prose_numbers("Main decisions") if n != "0.5"] == []
