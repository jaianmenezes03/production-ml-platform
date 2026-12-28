"""The file that the console shows has the numbers of the model card."""

import json
import re
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).parents[2]


def committed() -> dict[str, Any]:
    path = REPOSITORY / "frontend/src/evidence/history.json"
    history: dict[str, Any] = json.loads(path.read_bytes())
    return history


def card_rows(title: str) -> list[list[str]]:
    """The cells of the first table under a heading of the model card."""
    card = (REPOSITORY / "docs/model-card.md").read_text(encoding="utf-8")
    section = re.split(r"^#+ ", card.partition(f"# {title}\n")[2], maxsplit=1, flags=re.M)[0]
    table = re.search(r"(?:^\|.*\n)+", section, re.M)
    assert table is not None, title
    lines = table.group().splitlines()[2:]
    return [[cell.strip() for cell in line.strip("|").split("|")] for line in lines]


def interval(evaluation: dict[str, Any], name: str, digits: int) -> str:
    values = evaluation["metrics"][name]
    estimate, lower, upper = (
        f"{values[part]:.{digits}f}" for part in ("estimate", "lower", "upper")
    )
    return f"{estimate} ({lower} to {upper})"


def test_committed_file_has_the_final_results_of_the_model_card() -> None:
    history = committed()
    [version] = [
        item for item in history["versions"] if item["version"] == history["champion"]["version"]
    ]
    [run] = [item for item in history["runs"] if item["run_id"] == version["run_id"]]
    card = {name: values for name, *values in card_rows("Final results")}
    for column, split in enumerate(("validation", "test")):
        evaluation = run["evaluations"][split]
        baseline = evaluation["scenarios"][0]
        days = [evaluation["split_period"][f"{end}_timestamp"][:10] for end in ("first", "last")]
        assert {name: values[column] for name, values in card.items()} == {
            "Period": " to ".join(days),
            "Transactions": f"{evaluation['rows']:,}",
            "Frauds": f"{evaluation['frauds']:,}",
            "PR-AUC": interval(evaluation, "pr_auc", 3),
            "ROC-AUC": interval(evaluation, "roc_auc", 4),
            "Brier score": interval(evaluation, "brier", 5),
            "Simulated cost": f"{baseline['total_cost']:,.0f}",
            "Cost of approving everything": f"{baseline['approve_all_cost']:,.0f}",
            "Good transactions declined": f"{baseline['false_declines']:,}",
            "Transactions sent to review": f"{baseline['reviews']:,}",
        }
    card_text = (REPOSITORY / "docs/model-card.md").read_text(encoding="utf-8")
    validation, test = (
        f"{run['evaluations'][split]['scenarios'][0]['cost_reduction']:.1%}"
        for split in ("validation", "test")
    )
    assert f"on test is {test} below approving everything, against {validation} on" in card_text
    costs = [
        [
            f"{first['total_cost']:,.0f}",
            f"{second['total_cost']:,.0f}",
            f"{second['false_declines']:,}",
            f"{second['reviews']:,}",
        ]
        for first, second in zip(
            *(run["evaluations"][split]["scenarios"] for split in ("validation", "test")),
            strict=True,
        )
    ]
    assert costs == [values for _, *values in card_rows("Cost assumptions")]


def test_committed_file_has_the_study_of_the_model_card() -> None:
    runs = {run["run_id"][:8]: run for run in committed()["runs"]}
    named = [[cell.strip("`") for cell in row[1:]] for row in card_rows("Runs of this study")]
    assert len(named) == 8
    for title, group in (
        ("All validation cards", "validation"),
        ("Without the validation cards that contain only fraud", "validation_mixed_cards"),
    ):
        shown = [
            [
                text
                for run_id in pair
                for text in (
                    interval(runs[run_id]["evaluations"][group], "pr_auc", 3),
                    f"{runs[run_id]['evaluations'][group]['scenarios'][0]['total_cost']:,.0f}",
                )
            ]
            for pair in named
        ]
        assert shown == [values for _, *values in card_rows(title)]
    # The one run of the study with a decision that is off.
    [off] = [
        run["run_id"][:8]
        for run in runs.values()
        if run["evaluations"]["validation"]["scenarios"][0]["decline_threshold"] == "off"
    ]
    assert off == "392d673d"


def test_committed_file_has_the_attempts_of_the_model_card() -> None:
    passed, blocked = committed()["attempts"]
    assert passed["attempt_id"].startswith("26c4678e")
    assert passed["report"]["result"] == "passed"
    assert blocked["attempt_id"].startswith("e3c297fe")
    stopped = [gate["gate"] for gate in blocked["report"]["gates"] if not gate["passed"]]
    assert stopped == ["useful.cost", "not_worse.cost", "not_worse.interval"]
