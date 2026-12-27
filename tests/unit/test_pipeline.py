import json
import logging
import sys
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import mlflow.sklearn
import numpy as np
import pytest
from git import Git
from mlflow import MlflowClient
from training_data import ROWS, write_synthetic_splits

from fraud_platform.evaluation.cost import CostAssumptions, decision_cost
from fraud_platform.evaluation.thresholds import DecisionThresholds
from fraud_platform.training import pipeline
from fraud_platform.training.config import BootstrapSettings, TrainingConfig
from fraud_platform.training.dataset import TrainingData, load_training_data
from fraud_platform.training.pipeline import TrainingResult, train
from fraud_platform.training.tracking import DEVELOPMENT_EXPERIMENT

pytestmark = pytest.mark.slow

COSTS = CostAssumptions(
    missed_fraud_loss_share=1.0, review_cost=3.0, declined_good_cost=15.0, review_catch_share=0.8
)
CONFIG = TrainingConfig(
    seed=3,
    calibration_percent=25,
    models={
        "logistic_regression": {"max_iter": 500},
        "xgboost": {"n_estimators": 20, "max_depth": 3, "subsample": 0.8, "n_jobs": 2},
    },
    bootstrap=BootstrapSettings(resamples=20, confidence=0.9),
    costs=COSTS,
    sensitivity={"review_cost": [1.0, 3.0, 40.0], "declined_good_cost": [5.0]},
)
SCENARIOS = ["baseline", "review_cost=1", "review_cost=40", "declined_good_cost=5"]


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> str:
    root = tmp_path_factory.mktemp("mlflow")
    uri = f"sqlite:///{(root / 'mlflow.db').as_posix()}"
    MlflowClient(uri).create_experiment(DEVELOPMENT_EXPERIMENT, (root / "runs").as_uri())
    return uri


@pytest.fixture(autouse=True)
def client(store: str, monkeypatch: pytest.MonkeyPatch) -> MlflowClient:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", store)
    return MlflowClient(store)


@pytest.fixture(scope="module")
def splits(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_synthetic_splits(tmp_path_factory.mktemp("data") / "splits")


def run(data: TrainingData, config: TrainingConfig = CONFIG) -> TrainingResult:
    return train(config, data, {"rows": sum(ROWS.values())}, commit="c" * 40)


def with_labels(data: TrainingData, split: str, labels: np.ndarray) -> TrainingData:
    changed = replace(data.splits[split], labels=labels)
    return replace(data, splits={**data.splits, split: changed})


def thresholds(result: TrainingResult) -> dict[str, list[tuple[object, object]]]:
    return {
        name: [
            (scenario.to_dict()["review_threshold"], scenario.to_dict()["decline_threshold"])
            for scenario in evaluation.scenarios
        ]
        for name, evaluation in result.validation.items()
    }


def test_runs_hold_metrics_scenarios_and_a_usable_model(
    client: MlflowClient, splits: Path, tmp_path: Path
) -> None:
    data = load_training_data(splits, include_test=False)
    result = run(data)
    assert result.test is None
    assert set(result.run_ids) == set(CONFIG.models)
    costs = {name: found.baseline.total_cost for name, found in result.validation.items()}
    assert costs[result.selected] == min(costs.values())

    for name, run_id in result.run_ids.items():
        stored = client.get_run(run_id)
        assert stored.info.status == "FINISHED"
        params = stored.data.params
        settings = {f"model.{key}": str(value) for key, value in CONFIG.models[name].items()}
        assert {key: params[key] for key in params if key.startswith("model.")} == settings
        expected = {
            "model": name,
            "calibration": "sigmoid",
            "calibration_percent": "25",
            "cost.review_cost": "3.0",
            "bootstrap.resamples": "20",
            "bootstrap.confidence": "0.9",
            "rows.fit": "900",
            "rows.calibration": "300",
            "rows.validation": "400",
        }
        assert {key: params.get(key) for key in expected} == expected
        assert not {key for key in params if "test" in key}
        metrics = stored.data.metrics
        assert not {key for key in metrics if key.startswith("test")}
        assert metrics["selected"] == (name == result.selected)
        for metric in ("pr_auc", "roc_auc", "brier"):
            lower, estimate, upper = (
                metrics[f"validation.{metric}{end}"] for end in ("_lower", "", "_upper")
            )
            assert lower <= estimate <= upper
        assert "validation.brier_uncalibrated" in metrics

        local = Path(client.download_artifacts(run_id, "", str(tmp_path)))
        report = json.loads((local / "files/validation_sensitivity.json").read_text("utf-8"))
        assert [row["scenario"] for row in report] == SCENARIOS
        for row in report:
            prefix = f"validation.{row['scenario'].replace('=', '_')}"
            for key in ("total_cost", "fraud_loss", "false_declines", "reviews"):
                assert metrics[f"{prefix}.{key}"] == row[key]
        table = (local / "files/validation_sensitivity.md").read_text("utf-8")
        assert all(f"| {scenario} |" in table for scenario in SCENARIOS)
        assert (local / "figures/validation_calibration.png").is_file()
        assert (local / "figures/validation_sensitivity.png").is_file()

    # The saved model and the saved thresholds have to give the reported cost on their own.
    models = client.search_logged_models(
        [client.get_run(result.run_ids[result.selected]).info.experiment_id]
    )
    uri = next(
        model.model_uri
        for model in models
        if model.source_run_id == result.run_ids[result.selected]
    )
    validation = data.splits["validation"]
    scores = mlflow.sklearn.load_model(uri).predict_proba(validation.features)[:, 1]
    baseline = result.validation[result.selected].baseline
    limits = baseline.to_dict()
    decisions = DecisionThresholds(
        review=_limit(limits["review_threshold"]), decline=_limit(limits["decline_threshold"])
    ).decide(scores)
    cost = decision_cost(validation.labels, validation.amounts, decisions, COSTS)
    assert cost.total == pytest.approx(baseline.total_cost)


def _limit(value: object) -> float:
    return value if isinstance(value, float) else float("inf")


def test_two_runs_with_the_same_seed_give_the_same_metrics(
    client: MlflowClient, splits: Path
) -> None:
    data = load_training_data(splits, include_test=False)
    first, second = run(data), run(data)
    for name in CONFIG.models:
        metrics = [client.get_run(result.run_ids[name]).data.metrics for result in (first, second)]
        assert metrics[0] == metrics[1]


def test_only_the_selected_model_is_measured_on_test(client: MlflowClient, splits: Path) -> None:
    result = run(load_training_data(splits, include_test=True))
    assert result.test is not None
    assert result.test.baseline.transactions == ROWS["test"]
    for name, run_id in result.run_ids.items():
        measured = {key for key in client.get_run(run_id).data.metrics if key.startswith("test.")}
        assert bool(measured) == (name == result.selected)


def test_test_data_changes_neither_the_choice_nor_the_thresholds(splits: Path) -> None:
    data = load_training_data(splits, include_test=True)
    flipped = with_labels(data, "test", 1 - data.splits["test"].labels)
    first, second = run(data), run(flipped)
    assert first.test is not None
    assert second.test is not None
    assert first.test.baseline.total_cost != second.test.baseline.total_cost
    assert first.selected == second.selected
    assert thresholds(first) == thresholds(second)
    chosen = first.validation[first.selected].scenarios
    for on_test, on_validation in zip(first.test.scenarios, chosen, strict=True):
        assert on_test.review_threshold == on_validation.review_threshold
        assert on_test.decline_threshold == on_validation.decline_threshold


def test_validation_labels_do_not_reach_the_model(splits: Path) -> None:
    data = load_training_data(splits, include_test=False)
    flipped = with_labels(data, "validation", 1 - data.splits["validation"].labels)
    first, second = run(data), run(flipped)
    for name in CONFIG.models:
        np.testing.assert_array_equal(first.validation[name].scores, second.validation[name].scores)


def call_main(monkeypatch: pytest.MonkeyPatch, arguments: Mapping[str, object]) -> None:
    words = [str(word) for pair in arguments.items() for word in pair]
    monkeypatch.setattr(sys, "argv", ["pipeline", *words])
    pipeline.main()


@pytest.fixture
def anywhere(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, object]:
    """Arguments for a folder with git history and without data."""
    git = Git(tmp_path)
    git.init()
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    git.execute(["git", *identity, "commit", "--allow-empty", "-m", "test: start"])
    monkeypatch.chdir(tmp_path)
    config = Path(__file__).parents[2] / "configs/training.yaml"
    return {"--config": config, "--raw": tmp_path, "--splits": tmp_path}


def test_missing_data_stops_with_a_clear_message(
    monkeypatch: pytest.MonkeyPatch, anywhere: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as stop:
        call_main(monkeypatch, anywhere)
    assert stop.value.code == 1
    assert "file not found" in caplog.text


def test_the_chosen_server_is_checked_before_the_data(
    monkeypatch: pytest.MonkeyPatch, anywhere: dict[str, object], caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:1")
    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as stop:
        call_main(monkeypatch, anywhere)
    assert stop.value.code == 1
    assert "No MLflow server answered at 127.0.0.1:1 " in caplog.text
