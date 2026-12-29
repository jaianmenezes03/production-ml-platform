"""The page that follows numbers to their origin agrees with the committed results."""

import json
import re
from pathlib import Path
from typing import Any

REPOSITORY = Path(__file__).parents[2]
PAGE = (REPOSITORY / "docs/inspecting-experiments.md").read_text(encoding="utf-8")
# Checksums or digests, commits, and ids of runs or attempts.
FULL_ID = re.compile(r"\b(?:[0-9a-f]{64}|[0-9a-f]{40}|[0-9a-f]{32})\b")


def load(name: str) -> dict[str, Any]:
    content: dict[str, Any] = json.loads((REPOSITORY / name).read_bytes())
    return content


def section(title: str) -> str:
    return PAGE.partition(f"\n## {title}\n")[2].partition("\n## ")[0]


def champion() -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """The history, the version in use and its run."""
    history = load("frontend/src/evidence/history.json")
    number = history["champion"]["version"]
    [version] = [item for item in history["versions"] if item["version"] == number]
    [run] = [item for item in history["runs"] if item["run_id"] == version["run_id"]]
    return history, version, run


def test_final_cost_leads_to_its_run_commit_data_and_attempt() -> None:
    history, version, run = champion()
    text = section("The final cost")
    [baseline] = [
        item for item in run["evaluations"]["test"]["scenarios"] if item["scenario"] == "baseline"
    ]
    assert f"**{baseline['total_cost']:,.0f}**" in text
    assert dict(re.findall(r"- `(\w+\.parquet)` `(\w+)`", text)) == run["data_checksums"]
    assert f"/models/versions/{version['version']}`" in text
    assert set(FULL_ID.findall(text)) == {
        run["run_id"],
        run["git_commit"],
        *run["data_checksums"].values(),
        history["champion"]["attempt_id"],
    }


def test_blocked_promotion_leads_to_its_gates_run_and_commit() -> None:
    history, version, run = champion()
    text = section("A blocked promotion")
    [attempt] = [item for item in history["attempts"] if item["report"]["result"] == "blocked"]
    report = attempt["report"]
    blocked = {gate["gate"]: gate for gate in report["gates"] if not gate["passed"]}
    assert (len(blocked), len(report["gates"])) == (3, 8)
    useful, cost, interval = (
        blocked[name] for name in ("useful.cost", "not_worse.cost", "not_worse.interval")
    )
    assert re.findall(r"\| `([\w.]+)` \| ([\d.,]+) \| ([\d.,]+) \|", text) == [
        ("useful.cost", f"{useful['value']:.3f}", str(useful["limit"])),
        ("not_worse.cost", f"{cost['value']:,.0f}", f"{cost['limit']:,.0f}"),
        ("not_worse.interval", f"{interval['value']:.3f}", str(interval["limit"])),
    ]
    assert f"/models/attempts/{attempt['attempt_id']}`" in text
    assert f"version {report['candidate']['version']}, from the run" in text
    assert set(FULL_ID.findall(text)) == {
        attempt["attempt_id"],
        attempt["git_commit"],
        attempt["candidate_run_id"],
    }
    # The page says that both models have the same origin, and who set the limit.
    assert report["candidate"]["git_commit"] == run["git_commit"]
    assert report["candidate"]["data_checksums"] == run["data_checksums"]
    assert report["champion"]["version"] == version["version"]


def test_benchmark_leads_to_the_version_of_the_final_cost() -> None:
    _, version, _ = champion()
    text = section("A benchmark")
    benchmark = load("benchmarks/model.json")
    values = [
        run["cpu_seconds_per_prediction"] * 1000
        for run in benchmark["runs"]
        if (run["runtime"], run["threads"], run["clients"]) == ("xgboost", 1, 1)
    ]
    shown = f"{sum(values) / len(values):.2f} ms"
    assert f"**{shown}**" in text
    readme = (REPOSITORY / "README.md").read_text(encoding="utf-8")
    assert f"| XGBoost called directly, used by the service | {shown} |" in readme
    assert benchmark["model_digest"] == version["digest"]
    assert set(FULL_ID.findall(text)) == {benchmark["commit"], version["digest"]}


def test_each_commit_link_opens_the_commit_that_it_names() -> None:
    links = re.findall(r"\[`(\w+)`\]\(https://github\.com/[\w./-]+/commit/(\w+)\)", PAGE)
    assert len(links) == 3
    assert all(named == opened for named, opened in links)
