"""Train the candidates, calibrate them and choose the decision policy on validation data."""

import argparse
import json
import logging
import os
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from git import Git
from numpy.typing import NDArray
from sklearn.calibration import CalibratedClassifierCV
from sklearn.pipeline import Pipeline

from fraud_platform.evaluation.metrics import (
    Interval,
    bootstrap_intervals,
    brier_score,
    calibration_table,
    pr_auc,
    roc_auc,
)
from fraud_platform.evaluation.sensitivity import (
    Policy,
    ScenarioResult,
    choose_policies,
    evaluate_policies,
    one_at_a_time,
)
from fraud_platform.ingestion.download import DEFAULT_TARGET as DEFAULT_RAW
from fraud_platform.ingestion.split import DEFAULT_TARGET as DEFAULT_SPLITS
from fraud_platform.ingestion.validation import (
    DatasetValidationError,
    load_transactions,
    validate,
)
from fraud_platform.registry.server import (
    DEFAULT_TRACKING_URI,
    TrackingUnavailableError,
    require_server,
)
from fraud_platform.training.config import TrainingConfig, load_config
from fraud_platform.training.dataset import (
    TEST,
    TRAIN,
    VALIDATION,
    Examples,
    TrainingData,
    TrainingDataError,
    hold_out_latest,
    load_training_data,
)
from fraud_platform.training.models import TRUSTED_TYPES, calibrate, fit_model
from fraud_platform.training.reports import (
    calibration_figure,
    sensitivity_figure,
    sensitivity_table,
)
from fraud_platform.training.tracking import (
    OfficialRunError,
    RunIdentity,
    TrackedRun,
    require_reviewed_code,
    track_run,
)

logger = logging.getLogger(__name__)

DEFAULT_CONFIG = Path("configs/training.yaml")
# Enough groups to see the few high scores, since fraud is under 1% of the rows.
CALIBRATION_BINS = 500


@dataclass(frozen=True)
class Evaluation:
    """Results of one model on one split."""

    metrics: Mapping[str, Interval]
    scenarios: Sequence[ScenarioResult]
    scores: NDArray[np.float64]

    @property
    def baseline(self) -> ScenarioResult:
        return self.scenarios[0]


@dataclass(frozen=True)
class Candidate:
    name: str
    model: CalibratedClassifierCV
    policies: Sequence[Policy]
    uncalibrated_brier: float
    validation: Evaluation


@dataclass(frozen=True)
class TrainingResult:
    selected: str
    run_ids: Mapping[str, str]
    validation: Mapping[str, Evaluation]
    test: Evaluation | None


def _fraud_scores(
    model: Pipeline | CalibratedClassifierCV, examples: Examples
) -> NDArray[np.float64]:
    scores: NDArray[np.float64] = model.predict_proba(examples.features)[:, 1].astype(np.float64)
    return scores


def evaluate(
    examples: Examples,
    scores: NDArray[np.float64],
    policies: Sequence[Policy],
    config: TrainingConfig,
) -> Evaluation:
    return Evaluation(
        metrics=bootstrap_intervals(
            examples.labels,
            scores,
            examples.card_ids,
            {"pr_auc": pr_auc, "roc_auc": roc_auc, "brier": brier_score},
            resamples=config.bootstrap.resamples,
            seed=config.seed,
            confidence=config.bootstrap.confidence,
        ),
        scenarios=evaluate_policies(
            policies, labels=examples.labels, scores=scores, amounts=examples.amounts
        ),
        scores=scores,
    )


def train_candidate(
    name: str,
    config: TrainingConfig,
    fitting: Examples,
    calibration: Examples,
    validation: Examples,
) -> Candidate:
    fitted = fit_model(name, config.models[name], config.seed, fitting)
    model = calibrate(fitted, calibration)
    scores = _fraud_scores(model, validation)
    policies = choose_policies(
        one_at_a_time(config.costs, config.sensitivity),
        validation_labels=validation.labels,
        validation_scores=scores,
        validation_amounts=validation.amounts,
    )
    return Candidate(
        name=name,
        model=model,
        policies=policies,
        uncalibrated_brier=brier_score(validation.labels, _fraud_scores(fitted, validation)),
        validation=evaluate(validation, scores, policies, config),
    )


def log_evaluation(run: TrackedRun, split: str, examples: Examples, result: Evaluation) -> None:
    for name, interval in result.metrics.items():
        run.log_metric(
            f"{split}.{name}", interval.estimate, lower=interval.lower, upper=interval.upper
        )
    for scenario in result.scenarios:
        # Metric names cannot have an equals sign.
        prefix = f"{split}.{scenario.scenario.replace('=', '_')}"
        for name, value in scenario.to_dict().items():
            # A decision that is turned off has no threshold.
            if isinstance(value, int | float):
                run.log_metric(f"{prefix}.{name}", value)
    title = f"on {split} data, {run.identity.parameters['model']}"
    table = calibration_table(examples.labels, result.scores, CALIBRATION_BINS)
    run.log_figure(f"{split}_calibration", calibration_figure(table, f"Calibration {title}"))
    run.log_figure(
        f"{split}_sensitivity", sensitivity_figure(result.scenarios, f"Cost by premise {title}")
    )
    with tempfile.TemporaryDirectory() as folder:
        report = Path(folder) / f"{split}_sensitivity.json"
        rows = [scenario.to_dict() for scenario in result.scenarios]
        report.write_text(json.dumps(rows, indent=2, allow_nan=False), encoding="utf-8")
        run.log_file(report)
        readable = Path(folder) / f"{split}_sensitivity.md"
        readable.write_text(sensitivity_table(result.scenarios), encoding="utf-8")
        run.log_file(readable)


def model_parameters(config: TrainingConfig, name: str) -> dict[str, Any]:
    return {
        "model": name,
        "calibration": "sigmoid",
        "calibration_percent": config.calibration_percent,
        **{f"model.{key}": value for key, value in config.models[name].items()},
        **{f"cost.{key}": value for key, value in asdict(config.costs).items()},
        **{f"bootstrap.{key}": value for key, value in asdict(config.bootstrap).items()},
    }


def train(
    config: TrainingConfig,
    data: TrainingData,
    validation_report: Mapping[str, Any],
    *,
    commit: str,
    official: bool = False,
    repository: Path = Path(),
) -> TrainingResult:
    """One tracked run per model. The one with the lowest validation cost is selected.

    When `data` has the test split, only the selected model is measured on it, after its policy
    was chosen.
    """
    fitting, calibration = hold_out_latest(data.splits[TRAIN], config.calibration_percent)
    validation = data.splits[VALIDATION]
    parts = {"fit": fitting, "calibration": calibration, "validation": validation}
    candidates = {
        name: train_candidate(name, config, fitting, calibration, validation)
        for name in config.models
    }
    selected = min(
        candidates.values(), key=lambda candidate: candidate.validation.baseline.total_cost
    )
    test = None
    if TEST in data.splits:
        parts[TEST] = data.splits[TEST]
        scores = _fraud_scores(selected.model, parts[TEST])
        test = evaluate(parts[TEST], scores, selected.policies, config)

    run_ids = {}
    for name, candidate in candidates.items():
        identity = RunIdentity(
            data_checksums=data.checksums,
            git_commit=commit,
            validation_report=validation_report,
            rows={part: len(examples.labels) for part, examples in parts.items()},
            frauds={part: int(examples.labels.sum()) for part, examples in parts.items()},
            feature_names=list(fitting.features.columns),
            parameters=model_parameters(config, name),
            seed=config.seed,
        )
        with track_run(identity, official=official, repository=repository) as run:
            log_evaluation(run, VALIDATION, validation, candidate.validation)
            run.log_metric("validation.brier_uncalibrated", candidate.uncalibrated_brier)
            run.log_metric("selected", float(candidate is selected))
            if test is not None and candidate is selected:
                log_evaluation(run, TEST, parts[TEST], test)
            run.log_model(candidate.model, fitting.features, trusted_types=TRUSTED_TYPES)
        run_ids[name] = run.run_id
    return TrainingResult(
        selected=selected.name,
        run_ids=run_ids,
        validation={name: candidate.validation for name, candidate in candidates.items()},
        test=test,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--splits", type=Path, default=DEFAULT_SPLITS)
    parser.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    parser.add_argument("--official", action="store_true", help="needs a clean, updated main")
    parser.add_argument(
        "--final-test",
        action="store_true",
        help="measure the selected model on the test split. Use it once, for the final report",
    )
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        config = load_config(arguments.config)
        commit = Git(Path()).rev_parse("HEAD")
        # Checked before the training too, so that minutes of work are not lost at the end.
        if arguments.official:
            require_reviewed_code(Path(), commit)
        require_server(os.environ.get("MLFLOW_TRACKING_URI") or DEFAULT_TRACKING_URI)
        report = validate(load_transactions(arguments.raw))
        result = train(
            config,
            load_training_data(arguments.splits, include_test=arguments.final_test),
            asdict(report),
            commit=commit,
            official=arguments.official,
        )
    except (
        DatasetValidationError,
        OfficialRunError,
        TrackingUnavailableError,
        TrainingDataError,
    ) as error:
        logger.error("%s", error)
        sys.exit(1)
    for name, evaluation in result.validation.items():
        metric = evaluation.metrics["pr_auc"]
        logger.info(
            "%s: validation PR-AUC %.4f (%.4f to %.4f), simulated cost %.0f, run %s",
            name,
            metric.estimate,
            metric.lower,
            metric.upper,
            evaluation.baseline.total_cost,
            result.run_ids[name],
        )
    logger.info("Selected: %s", result.selected)
    logger.info("\n%s", sensitivity_table(result.validation[result.selected].scenarios))
    if result.test is not None:
        logger.info("Test\n%s", sensitivity_table(result.test.scenarios))


if __name__ == "__main__":
    main()
