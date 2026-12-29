"""Says if a training on another machine agrees with the committed results.

Both sides are files written by `fraud_platform.registry.export`, so MLflow is not needed here.
"""

import argparse
import logging
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

logger = logging.getLogger(__name__)

OURS = Path("frontend/src/evidence/history.json")
YOURS = Path("artifacts/history.json")
# The splits that a training reads. The test split stays closed.
SPLITS = ("train.parquet", "validation.parquet")
# How far each measure can be from ours, as a share of it. The smallest change of cost in the study
# of the simulator is 1.3%, so a model that learned from other columns does not pass as the same.
TOLERANCE = 0.01


class CompareError(ValueError):
    """There is nothing to compare."""


class _Part(BaseModel):
    model_config = ConfigDict(frozen=True, allow_inf_nan=False)


class _Estimate(_Part):
    estimate: float = Field(gt=0)


class _Metrics(_Part):
    pr_auc: _Estimate
    brier: _Estimate


class _Scenario(_Part):
    scenario: str
    total_cost: float = Field(gt=0)


class _Evaluation(_Part):
    rows: int
    frauds: int
    metrics: _Metrics
    scenarios: tuple[_Scenario, ...]


class Run(_Part):
    run_id: str
    started_at: str
    git_commit: str
    data_checksums: Mapping[str, str]
    model: str
    variant: str | None
    selected: bool | None
    seed: int
    parameters: Mapping[str, str | int | float]
    features: tuple[str, ...]
    evaluations: Mapping[str, _Evaluation]


class _Version(_Part):
    run_id: str
    digest: str


class History(_Part):
    kind: Literal["fraud-platform-history"]
    schema_version: Literal[1]
    versions: tuple[_Version, ...]
    runs: tuple[Run, ...]


def newest_runs(history: History) -> dict[str, Run]:
    """The last training of each model, without the runs of the study of the simulator."""
    runs = sorted(history.runs, key=lambda run: run.started_at)
    return {run.model: run for run in runs if run.variant is None}


def measures(run: Run) -> dict[str, float]:
    validation = run.evaluations.get("validation")
    scenarios = validation.scenarios if validation else ()
    costs = [one.total_cost for one in scenarios if one.scenario == "baseline"]
    if validation is None or len(costs) != 1:
        raise CompareError(f"Run {run.run_id} has no result on validation")
    return {
        "simulated cost": costs[0],
        "PR-AUC": validation.metrics.pr_auc.estimate,
        "Brier score": validation.metrics.brier.estimate,
    }


def _settings(run: Run) -> dict[str, object]:
    validation = run.evaluations["validation"]
    return {
        **{f"the checksum of {name}": run.data_checksums.get(name) for name in SPLITS},
        "the settings": run.parameters,
        "the seed": run.seed,
        "the features": run.features,
        "the list of cost scenarios": {one.scenario for one in validation.scenarios},
        "the rows of validation": (validation.rows, validation.frauds),
        "the choice of the model": run.selected,
    }


def problems_of(ours: Run, found: Run) -> list[str]:
    theirs, values = _settings(found), measures(found)
    problems = [
        f"{found.model}: {name} is not the same"
        for name, value in _settings(ours).items()
        if value != theirs[name]
    ]
    problems += [
        f"{found.model}: {name} is {values[name]:.6g}, and ours is {value:.6g}"
        for name, value in measures(ours).items()
        if abs(values[name] - value) > TOLERANCE * value
    ]
    # Only the chosen model is measured on the test split, but both runs keep its checksum.
    if "test" in found.evaluations or "test.parquet" in found.data_checksums:
        problems.append(f"{found.model}: the test split was opened")
    return problems


def _digest(history: History, run: Run) -> str:
    return next((one.digest for one in history.versions if one.run_id == run.run_id), "no version")


def compare(ours: History, found: History) -> tuple[list[str], list[str]]:
    """What is shown, and what does not agree."""
    expected, trained = newest_runs(ours), newest_runs(found)
    if not expected:
        raise CompareError("Our file has no training")
    if {run.run_id for run in ours.runs} & {run.run_id for run in trained.values()}:
        raise CompareError("These are the committed results, so there is nothing to compare")
    shown, problems = [], []
    for model, run in expected.items():
        yours = trained.get(model)
        if yours is None:
            problems.append(f"{model}: it was not trained")
            continue
        values = measures(yours)
        shown += [
            f"{model}, {name}: {value:.6g} in ours, {values[name]:.6g} in yours"
            for name, value in measures(run).items()
        ]
        shown += [
            f"{model}, commit: {run.git_commit} in ours, {yours.git_commit} in yours",
            f"{model}, digest: {_digest(ours, run)} in ours, {_digest(found, yours)} in yours",
        ]
        problems += problems_of(run, yours)
    return shown, problems


def _read(path: Path) -> History:
    try:
        return History.model_validate_json(path.read_bytes())
    except (OSError, ValidationError) as error:
        raise CompareError(f"{path} cannot be read as exported results: {error}") from error


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path, nargs="?", default=YOURS)
    parser.add_argument("--ours", type=Path, default=OURS)
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        shown, problems = compare(_read(options.ours), _read(options.result))
    except CompareError as error:
        logger.error("%s", error)
        return 1
    for line in shown:
        logger.info("%s", line)
    if problems:
        logger.error("It does not agree with the committed results")
        for line in problems:
            logger.error("  %s", line)
        return 1
    logger.info("It agrees with the committed results, within %.0f%%", TOLERANCE * 100)
    return 0


if __name__ == "__main__":
    sys.exit(main())
