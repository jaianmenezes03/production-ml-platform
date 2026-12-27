import json
import logging
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from git import Git
from mlflow import MlflowClient
from training_data import ROWS, write_synthetic_splits

from fraud_platform.evaluation.cost import CostAssumptions
from fraud_platform.training import artifacts
from fraud_platform.training.artifacts import (
    VARIANTS,
    Variant,
    VariantResult,
    artifacts_table,
    measure_artifacts,
    only_fraud_cards,
)
from fraud_platform.training.config import BootstrapSettings, TrainingConfig
from fraud_platform.training.dataset import TrainingData, TrainingDataError, load_training_data
from fraud_platform.training.pipeline import train
from fraud_platform.training.tracking import DEVELOPMENT_EXPERIMENT

pytestmark = pytest.mark.slow

CONFIG = TrainingConfig(
    seed=3,
    calibration_percent=25,
    models={
        "logistic_regression": {"max_iter": 500},
        "xgboost": {"n_estimators": 20, "max_depth": 3, "subsample": 0.8, "n_jobs": 2},
    },
    bootstrap=BootstrapSettings(resamples=20, confidence=0.9),
    costs=CostAssumptions(
        missed_fraud_loss_share=1.0,
        review_cost=3.0,
        declined_good_cost=15.0,
        review_catch_share=0.8,
    ),
    sensitivity={"review_cost": [1.0]},
)
# Numbers that no card of the synthetic data has.
FIT_CARD, CALIBRATION_CARD, VALIDATION_CARD = 100, 101, 102
HISTORY = {
    *(
        f"card_{kind}_{window}"
        for kind in ("count", "amount_sum", "amount_mean")
        for window in ("1h", "1d", "7d", "30d")
    ),
    "card_seconds_since_last",
}
REMOVED = {
    "complete": set(),
    "without_only_fraud_cards": set(),
    "without_card_count_30d": {"card_count_30d"},
    "without_card_history": HISTORY,
    "without_hour": {"hour_of_day"},
    "without_amount": {"amt"},
    "without_hour_and_amount": {"hour_of_day", "amt"},
    "without_all": {"hour_of_day", "amt", *HISTORY},
}
WITHOUT_CARDS = {"without_only_fraud_cards", "without_all"}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> MlflowClient:
    root = tmp_path_factory.mktemp("mlflow")
    uri = f"sqlite:///{(root / 'mlflow.db').as_posix()}"
    client = MlflowClient(uri)
    client.create_experiment(DEVELOPMENT_EXPERIMENT, (root / "runs").as_uri())
    return client


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> TrainingData:
    """Three frauds go to a new card in each part of the period, so three cards have only fraud."""
    loaded = load_training_data(
        write_synthetic_splits(tmp_path_factory.mktemp("data") / "splits"), include_test=False
    )
    splits = dict(loaded.splits)
    for split, card, first in (
        ("train", FIT_CARD, 0),
        ("train", CALIBRATION_CARD, 900),
        ("validation", VALIDATION_CARD, 0),
    ):
        examples = splits[split]
        cards = examples.card_ids.copy()
        cards[first + np.flatnonzero(examples.labels[first:] == 1)[:3]] = card
        splits[split] = replace(examples, card_ids=cards)
    return replace(loaded, splits=splits)


@pytest.fixture(scope="module")
def results(client: MlflowClient, data: TrainingData) -> list[VariantResult]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MLFLOW_TRACKING_URI", client.tracking_uri)
        return measure_artifacts(CONFIG, data, {"rows": sum(ROWS.values())}, commit="c" * 40)


def test_only_cards_without_any_good_transaction_are_found(data: TrainingData) -> None:
    train_split, validation = data.splits["train"], data.splits["validation"]
    assert only_fraud_cards(train_split).tolist() == [FIT_CARD, CALIBRATION_CARD]
    assert only_fraud_cards(train_split, validation).tolist() == [
        FIT_CARD,
        CALIBRATION_CARD,
        VALIDATION_CARD,
    ]
    # One good transaction in another split is enough to clear a card.
    cards = validation.card_ids.copy()
    cards[np.flatnonzero(validation.labels == 0)[0]] = FIT_CARD
    cleared = replace(validation, card_ids=cards)
    assert only_fraud_cards(train_split, cleared).tolist() == [CALIBRATION_CARD, VALIDATION_CARD]


def test_data_without_these_cards_is_refused(data: TrainingData) -> None:
    examples = data.splits["train"]
    one_card = replace(examples, card_ids=np.zeros_like(examples.card_ids))
    with pytest.raises(TrainingDataError, match="nothing to compare"):
        only_fraud_cards(one_card)


def test_a_variant_that_removes_nothing_by_mistake_is_refused() -> None:
    for variant in (Variant("wrong", columns=("amt", "other")), Variant("wrong", prefix="other_")):
        with pytest.raises(ValueError, match="wrong removes columns"):
            variant.removed(["amt", "hour_of_day"])


def test_every_variant_and_model_has_a_run_with_the_right_inputs(
    client: MlflowClient, data: TrainingData, results: list[VariantResult]
) -> None:
    assert {(result.variant, result.model) for result in results} == {
        (variant, model) for variant in REMOVED for model in CONFIG.models
    }
    assert len(results) == len(VARIANTS) * len(CONFIG.models)
    everything = set(data.splits["train"].features.columns)
    train_frauds = int(data.splits["train"].labels.sum())
    for result in results:
        stored = client.get_run(result.run_id)
        assert stored.info.status == "FINISHED"
        params = stored.data.params
        assert params["variant"] == result.variant
        assert params["model"] == result.model
        dropped = 3 if result.variant in WITHOUT_CARDS else 0
        assert params["rows.fit"] == str(900 - dropped)
        assert params["rows.calibration"] == str(300 - dropped)
        assert int(params["frauds.fit"]) + int(params["frauds.calibration"]) == (
            train_frauds - 2 * dropped
        )
        # Everyone is measured on the same rows.
        assert params["rows.validation"] == "400"
        assert params["rows.validation_mixed_cards"] == "397"
        assert not {key for key in params if "test" in key}

        identity = client.download_artifacts(result.run_id, "identity.json")
        names = set(json.loads(Path(identity).read_text("utf-8"))["feature_names"])
        assert names == everything - REMOVED[result.variant]

        metrics = stored.data.metrics
        for prefix, found in (
            ("validation", result.all_cards),
            ("validation_mixed_cards", result.mixed_cards),
        ):
            assert metrics[f"{prefix}.pr_auc"] == found.metrics["pr_auc"].estimate
            assert metrics[f"{prefix}.baseline.total_cost"] == found.baseline.total_cost
            assert [scenario.scenario for scenario in found.scenarios] == ["baseline"]


def test_the_complete_variant_repeats_the_main_training(
    client: MlflowClient,
    data: TrainingData,
    results: list[VariantResult],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", client.tracking_uri)
    main = train(CONFIG, data, {"rows": sum(ROWS.values())}, commit="c" * 40)
    for result in results:
        if result.variant == "complete":
            expected = main.validation[result.model]
            np.testing.assert_array_equal(result.all_cards.scores, expected.scores)
            assert result.all_cards.baseline == expected.baseline


def test_the_second_group_only_leaves_out_the_cards_with_only_fraud(
    data: TrainingData, results: list[VariantResult]
) -> None:
    kept = data.splits["validation"].card_ids != VALIDATION_CARD
    for result in results:
        np.testing.assert_array_equal(result.mixed_cards.scores, result.all_cards.scores[kept])
        assert result.mixed_cards.baseline.transactions == 397


def test_validation_labels_do_not_change_what_the_models_learn(
    client: MlflowClient,
    data: TrainingData,
    results: list[VariantResult],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A good transaction in validation clears a card that had only fraud in training."""
    monkeypatch.setenv("MLFLOW_TRACKING_URI", client.tracking_uri)
    validation = data.splits["validation"]
    cards = validation.card_ids.copy()
    cards[np.flatnonzero(validation.labels == 0)[0]] = FIT_CARD
    changed = replace(
        data, splits={**data.splits, "validation": replace(validation, card_ids=cards)}
    )
    variants = [variant for variant in VARIANTS if variant.name == "without_only_fraud_cards"]
    again = measure_artifacts(CONFIG, changed, {}, commit="c" * 40, variants=variants)
    before = {
        result.model: result.all_cards.scores
        for result in results
        if result.variant == "without_only_fraud_cards"
    }
    assert {result.model for result in again} == set(CONFIG.models)
    for result in again:
        np.testing.assert_array_equal(result.all_cards.scores, before[result.model])


def test_the_test_split_is_refused(data: TrainingData) -> None:
    splits = {**data.splits, "test": data.splits["validation"]}
    with pytest.raises(ValueError, match="Only the training and validation splits"):
        measure_artifacts(CONFIG, replace(data, splits=splits), {}, commit="c" * 40)


def test_the_table_has_a_line_per_run(results: list[VariantResult]) -> None:
    lines = artifacts_table(results).splitlines()
    assert len(lines) == 2 + len(results)
    first = results[0]
    metric = first.all_cards.metrics["pr_auc"]
    assert lines[2].startswith(
        f"| logistic_regression | complete | {metric.estimate:.3f} ({metric.lower:.3f} to"
    )
    assert lines[2].endswith(f"| `{first.run_id[:8]}` |")
    assert {line.count("|") for line in lines} == {8}


@pytest.fixture
def anywhere(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The command, called from a folder with git history and without data."""
    git = Git(tmp_path)
    git.init()
    identity = ["-c", "user.name=T", "-c", "user.email=t@example.com"]
    git.execute(["git", *identity, "commit", "--allow-empty", "-m", "test: start"])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MLFLOW_TRACKING_URI", f"sqlite:///{(tmp_path / 'm.db').as_posix()}")
    config = Path(__file__).parents[2] / "configs/training.yaml"
    words = ["--config", config, "--raw", tmp_path, "--splits", tmp_path]
    monkeypatch.setattr(sys, "argv", ["artifacts", *map(str, words)])


def test_missing_data_stops_with_a_clear_message(
    anywhere: None, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as stop:
        artifacts.main()
    assert stop.value.code == 1
    assert "file not found" in caplog.text


def test_the_chosen_server_is_checked_before_the_data(
    monkeypatch: pytest.MonkeyPatch, anywhere: None, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:1")
    with caplog.at_level(logging.ERROR), pytest.raises(SystemExit) as stop:
        artifacts.main()
    assert stop.value.code == 1
    assert "No MLflow server answered at 127.0.0.1:1 " in caplog.text


def test_the_command_never_asks_for_the_test_split(
    monkeypatch: pytest.MonkeyPatch, anywhere: None
) -> None:
    asked = []

    def load(folder: Path, *, include_test: bool) -> TrainingData:
        asked.append(include_test)
        raise TrainingDataError("stop here")

    monkeypatch.setattr(artifacts, "load_transactions", lambda folder: None)
    monkeypatch.setattr(artifacts, "validate", lambda transactions: CONFIG.bootstrap)
    monkeypatch.setattr(artifacts, "load_training_data", load)
    with pytest.raises(SystemExit):
        artifacts.main()
    assert asked == [False]
