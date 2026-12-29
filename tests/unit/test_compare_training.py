"""The answer about a training that was done again on another machine."""

import json
from pathlib import Path
from typing import Any

import pytest

from fraud_platform.training.compare import OURS, main

REPOSITORY = Path(__file__).parents[2]
COMMITTED = REPOSITORY / OURS
Content = dict[str, Any]


def again() -> Content:
    """Our last training, as if another person had made it."""
    content: Content = json.loads(COMMITTED.read_bytes())
    content["runs"] = [
        run
        for run in content["runs"]
        if run["git_commit"].startswith("c4bc769") and run["variant"] is None
    ]
    assert [run["model"] for run in content["runs"]] == ["logistic_regression", "xgboost"]
    for number, run in enumerate(content["runs"]):
        run["run_id"], run["git_commit"] = str(number) * 32, "a" * 40
        run["evaluations"].pop("test", None)
        run["data_checksums"].pop("test.parquet")
    content["versions"] = [{**content["versions"][0], "run_id": "1" * 32, "digest": "b" * 64}]
    return content


def xgboost(content: Content) -> Content:
    [run] = [run for run in content["runs"] if run["model"] == "xgboost"]
    found: Content = run
    return found


def baseline(run: Content) -> Content:
    rows = run["evaluations"]["validation"]["scenarios"]
    [found] = [row for row in rows if row["scenario"] == "baseline"]
    row: Content = found
    return row


def answer(content: object, folder: Path) -> int:
    path = folder / "history.json"
    path.write_text(json.dumps(content), encoding="utf-8")
    return main([str(path), "--ours", str(COMMITTED)])


def test_same_results_with_another_digest_agree(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO")
    before = COMMITTED.read_bytes()
    assert answer(again(), tmp_path) == 0
    for expected in (
        "xgboost, simulated cost: 15059.4 in ours, 15059.4 in yours",
        "logistic_regression, PR-AUC: 0.667308 in ours, 0.667308 in yours",
        # The start of the digest of version 1, copied by hand.
        "xgboost, digest: 0f1fc5a0e6859a82",
        f"in ours, {'b' * 64} in yours",
        "logistic_regression, digest: e769377bd3adc16c",
        "in ours, no version in yours",
        f"in ours, {'a' * 40} in yours",
        "It agrees with the committed results, within 1%",
    ):
        assert expected in caplog.text
    assert COMMITTED.read_bytes() == before


@pytest.mark.parametrize("measure", ["cost", "pr_auc", "brier"])
@pytest.mark.parametrize(("change", "code"), [(1.009, 0), (0.991, 0), (1.011, 1), (0.989, 1)])
def test_each_measure_has_a_tolerance(
    tmp_path: Path, measure: str, change: float, code: int
) -> None:
    content = again()
    if measure == "cost":
        baseline(xgboost(content))["total_cost"] *= change
    else:
        xgboost(content)["evaluations"]["validation"]["metrics"][measure]["estimate"] *= change
    assert answer(content, tmp_path) == code


def test_model_without_one_feature_is_not_the_same_result(tmp_path: Path) -> None:
    """The smallest effect in the study of the simulator, with the settings of the real training."""
    content = again()
    study = json.loads(COMMITTED.read_bytes())["runs"]
    [other] = [
        run
        for run in study
        if run["variant"] == "without_card_count_30d" and run["model"] == "logistic_regression"
    ]
    [run] = [run for run in content["runs"] if run["model"] == "logistic_regression"]
    run["evaluations"]["validation"] = other["evaluations"]["validation"]
    assert answer(content, tmp_path) == 1


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"data_checksums": {"train.parquet": "c" * 64}}, "the checksum of train.parquet"),
        ({"seed": 1}, "the seed"),
        ({"features": ["amount"]}, "the features"),
        ({"parameters": {"model": "xgboost"}}, "the settings"),
        ({"selected": False}, "the choice of the model"),
    ],
)
def test_another_training_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, change: Content, problem: str
) -> None:
    content = again()
    xgboost(content).update(change)
    assert answer(content, tmp_path) == 1
    assert f"xgboost: {problem} is not the same" in caplog.text


def test_other_rows_are_refused(tmp_path: Path) -> None:
    content = again()
    xgboost(content)["evaluations"]["validation"]["frauds"] += 1
    assert answer(content, tmp_path) == 1


def test_opened_test_split_is_refused(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    content = again()
    results = xgboost(content)["evaluations"]
    results["test"] = results["validation"]
    assert answer(content, tmp_path) == 1
    assert "xgboost: the test split was opened" in caplog.text


def test_test_split_read_without_a_result_is_refused(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The model that was not chosen has only the checksum."""
    content = again()
    content["runs"][0]["data_checksums"]["test.parquet"] = "d" * 64
    assert answer(content, tmp_path) == 1
    assert "logistic_regression: the test split was opened" in caplog.text


def test_other_cost_scenarios_are_refused(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    content = again()
    xgboost(content)["evaluations"]["validation"]["scenarios"][-1]["scenario"] = "review_cost=99"
    assert answer(content, tmp_path) == 1
    assert "xgboost: the list of cost scenarios is not the same" in caplog.text


def test_missing_model_is_refused(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    content = again()
    content["runs"] = [xgboost(content)]
    assert answer(content, tmp_path) == 1
    assert "logistic_regression: it was not trained" in caplog.text


def test_last_training_is_the_one_compared(tmp_path: Path) -> None:
    content = again()
    older = json.loads(json.dumps(xgboost(content)))
    older.update(run_id="2" * 32, started_at="2020-01-01T00:00:00.000Z")
    baseline(older)["total_cost"] *= 2
    content["runs"].append(older)
    assert answer(content, tmp_path) == 0
    older["started_at"] = "2099-01-01T00:00:00.000Z"
    assert answer(content, tmp_path) == 1


def test_our_own_file_is_not_a_second_result(caplog: pytest.LogCaptureFixture) -> None:
    assert main([str(COMMITTED), "--ours", str(COMMITTED)]) == 1
    assert "nothing to compare" in caplog.text


def test_unreadable_results_are_refused(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    assert main([str(tmp_path / "missing.json"), "--ours", str(COMMITTED)]) == 1
    assert answer({"kind": "other"}, tmp_path) == 1
    broken = again()
    baseline(xgboost(broken))["total_cost"] = float("nan")
    assert answer(broken, tmp_path) == 1
    without = again()
    xgboost(without)["evaluations"] = {}
    assert answer(without, tmp_path) == 1
    assert "has no result on validation" in caplog.text


@pytest.mark.parametrize("times", [0, 2])
def test_one_baseline_cost_is_needed(tmp_path: Path, times: int) -> None:
    content = again()
    row = baseline(xgboost(content))
    xgboost(content)["evaluations"]["validation"]["scenarios"] = [row] * times
    assert answer(content, tmp_path) == 1


def test_our_file_needs_a_training(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    empty = tmp_path / "ours.json"
    empty.write_text(json.dumps({**again(), "runs": []}), encoding="utf-8")
    assert main([str(COMMITTED), "--ours", str(empty)]) == 1
    assert "Our file has no training" in caplog.text
