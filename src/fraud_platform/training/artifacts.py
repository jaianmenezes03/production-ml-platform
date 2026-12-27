"""Measure how much of the result comes from artifacts of the simulator.

Both models are trained again without each artifact. The test split is never opened here.
"""

import argparse
import logging
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
from git import Git
from numpy.typing import NDArray

from fraud_platform.evaluation.sensitivity import choose_policies, one_at_a_time
from fraud_platform.features.calendar import HOUR
from fraud_platform.features.schema import AMOUNT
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
    TRAIN,
    VALIDATION,
    Examples,
    TrainingData,
    TrainingDataError,
    hold_out_latest,
    load_training_data,
)
from fraud_platform.training.models import TRUSTED_TYPES
from fraud_platform.training.pipeline import (
    DEFAULT_CONFIG,
    Evaluation,
    evaluate,
    log_evaluation,
    model_parameters,
    train_candidate,
)
from fraud_platform.training.tracking import (
    OfficialRunError,
    RunIdentity,
    require_reviewed_code,
    track_run,
)

logger = logging.getLogger(__name__)

CARD_COUNT_30D = "card_count_30d"
CARD_HISTORY = "card_"
# Validation without the cards that contain only fraud.
MIXED_CARDS = "validation_mixed_cards"


@dataclass(frozen=True)
class Variant:
    """What is taken away before training. A prefix removes every column that starts with it."""

    name: str
    columns: tuple[str, ...] = ()
    prefix: str | None = None
    drop_only_fraud_cards: bool = False

    def removed(self, features: Sequence[str]) -> list[str]:
        absent = set(self.columns) - set(features)
        removed = [
            name
            for name in features
            if name in self.columns or (self.prefix is not None and name.startswith(self.prefix))
        ]
        if absent or (self.prefix is not None and not removed):
            raise ValueError(f"{self.name} removes columns that the features do not have")
        return removed


VARIANTS = (
    Variant("complete"),
    Variant("without_only_fraud_cards", drop_only_fraud_cards=True),
    Variant("without_card_count_30d", columns=(CARD_COUNT_30D,)),
    Variant("without_card_history", prefix=CARD_HISTORY),
    Variant("without_hour", columns=(HOUR,)),
    Variant("without_amount", columns=(AMOUNT,)),
    Variant("without_hour_and_amount", columns=(HOUR, AMOUNT)),
    Variant("without_all", columns=(HOUR, AMOUNT), prefix=CARD_HISTORY, drop_only_fraud_cards=True),
)


@dataclass(frozen=True)
class VariantResult:
    variant: str
    model: str
    run_id: str
    all_cards: Evaluation
    mixed_cards: Evaluation


def only_fraud_cards(*parts: Examples) -> NDArray[np.int64]:
    """Cards without a single good transaction in the parts received."""
    cards = np.concatenate([examples.card_ids for examples in parts])
    labels = np.concatenate([examples.labels for examples in parts])
    found = np.setdiff1d(cards, cards[labels == 0])
    if not found.size:
        raise TrainingDataError("No card contains only fraud, so there is nothing to compare")
    return found


def _select(examples: Examples, rows: NDArray[np.bool_]) -> Examples:
    return Examples(
        features=examples.features[rows],
        labels=examples.labels[rows],
        amounts=examples.amounts[rows],
        card_ids=examples.card_ids[rows],
        times=examples.times[rows],
    )


def measure_artifacts(
    config: TrainingConfig,
    data: TrainingData,
    validation_report: Mapping[str, Any],
    *,
    commit: str,
    official: bool = False,
    repository: Path = Path(),
    variants: Sequence[Variant] = VARIANTS,
) -> list[VariantResult]:
    """One tracked run per variant and model.

    Every variant is measured on the same rows, with thresholds chosen for those rows. The second
    group leaves out the cards that contain only fraud, whether or not the model learned from them.
    """
    if data.splits.keys() != {TRAIN, VALIDATION}:
        raise ValueError("Only the training and validation splits can be used here")
    # The other cost premises are measured by the main training.
    config = replace(config, sensitivity={})
    # Cut before removing any card, so every variant has the same calibration period.
    whole_fitting, whole_calibration = hold_out_latest(
        data.splits[TRAIN], config.calibration_percent
    )
    whole_validation = data.splits[VALIDATION]
    # Validation labels never decide what a model learns from, only which rows are reported.
    left_out_of_training = only_fraud_cards(data.splits[TRAIN])
    left_out_of_report = only_fraud_cards(data.splits[TRAIN], whole_validation)
    in_mixed = ~np.isin(whole_validation.card_ids, left_out_of_report)

    results = []
    for variant in variants:
        removed = variant.removed([str(name) for name in whole_fitting.features])
        fitting, calibration, validation = (
            replace(part, features=part.features.drop(columns=removed))
            for part in (whole_fitting, whole_calibration, whole_validation)
        )
        if variant.drop_only_fraud_cards:
            fitting, calibration = (
                _select(part, ~np.isin(part.card_ids, left_out_of_training))
                for part in (fitting, calibration)
            )
        mixed = _select(validation, in_mixed)
        parts = {
            "fit": fitting,
            "calibration": calibration,
            VALIDATION: validation,
            MIXED_CARDS: mixed,
        }
        for name in config.models:
            candidate = train_candidate(name, config, fitting, calibration, validation)
            scores = candidate.validation.scores[in_mixed]
            policies = choose_policies(
                one_at_a_time(config.costs, config.sensitivity),
                validation_labels=mixed.labels,
                validation_scores=scores,
                validation_amounts=mixed.amounts,
            )
            on_mixed = evaluate(mixed, scores, policies, config)
            identity = RunIdentity(
                data_checksums=data.checksums,
                git_commit=commit,
                validation_report=validation_report,
                rows={part: len(examples.labels) for part, examples in parts.items()},
                frauds={part: int(examples.labels.sum()) for part, examples in parts.items()},
                feature_names=list(fitting.features.columns),
                parameters={**model_parameters(config, name), "variant": variant.name},
                seed=config.seed,
            )
            with track_run(identity, official=official, repository=repository) as run:
                log_evaluation(run, VALIDATION, validation, candidate.validation)
                log_evaluation(run, MIXED_CARDS, mixed, on_mixed)
                run.log_model(candidate.model, fitting.features, trusted_types=TRUSTED_TYPES)
            results.append(
                VariantResult(variant.name, name, run.run_id, candidate.validation, on_mixed)
            )
            logger.info("%s, %s: run %s", variant.name, name, run.run_id)
    return results


def _cells(result: Evaluation) -> str:
    metric = result.metrics["pr_auc"]
    return (
        f"{metric.estimate:.3f} ({metric.lower:.3f} to {metric.upper:.3f}) "
        f"| {result.baseline.total_cost:,.0f}"
    )


def artifacts_table(results: Sequence[VariantResult]) -> str:
    lines = [
        "| Model | Variant | PR-AUC | Cost | PR-AUC, mixed cards | Cost, mixed cards | Run |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    lines += [
        f"| {result.model} | {result.variant} | {_cells(result.all_cards)} "
        f"| {_cells(result.mixed_cards)} | `{result.run_id[:8]}` |"
        for result in sorted(results, key=lambda result: result.model)
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--splits", type=Path, default=DEFAULT_SPLITS)
    parser.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    parser.add_argument("--official", action="store_true", help="needs a clean, updated main")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        config = load_config(arguments.config)
        commit = Git(Path()).rev_parse("HEAD")
        if arguments.official:
            require_reviewed_code(Path(), commit)
        require_server(os.environ.get("MLFLOW_TRACKING_URI") or DEFAULT_TRACKING_URI)
        report = validate(load_transactions(arguments.raw))
        results = measure_artifacts(
            config,
            load_training_data(arguments.splits, include_test=False),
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
    logger.info("\n%s", artifacts_table(results))


if __name__ == "__main__":
    main()
