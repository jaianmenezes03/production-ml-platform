"""Try to make the model of an official run the champion, see ADR-012."""

import argparse
import logging
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from git import Git, GitCommandError
from numpy.typing import NDArray

from fraud_platform.evaluation.comparison import CostComparison, compare_costs
from fraud_platform.evaluation.cost import CostAssumptions, CostBreakdown, Decision, decision_cost
from fraud_platform.evaluation.gates import (
    GateReport,
    Measurements,
    PromotionRules,
    evaluate_gates,
    load_rules,
)
from fraud_platform.evaluation.thresholds import DecisionThresholds
from fraud_platform.ingestion.split import DEFAULT_TARGET as DEFAULT_SPLITS
from fraud_platform.registry.promotion import (
    PromotionRefusedError,
    current_champion,
    move_champion,
    open_attempt,
    save_report,
)
from fraud_platform.registry.server import TrackingUnavailableError
from fraud_platform.registry.versions import (
    ModelVersion,
    VersionRefusedError,
    register_model,
    stored_files,
)
from fraud_platform.training.config import load_config
from fraud_platform.training.dataset import (
    VALIDATION,
    Examples,
    TrainingDataError,
    declared_checksums,
    load_training_data,
)
from fraud_platform.training.pipeline import DEFAULT_CONFIG
from fraud_platform.training.tracking import OfficialRunError, require_reviewed_code

# isort: split
import mlflow
import mlflow.sklearn
from mlflow.models import Model

logger = logging.getLogger(__name__)

# Not an option of the command, because other limits would be a way to skip a gate.
RULES = Path("configs/promotion.yaml")
MAIN = "refs/remotes/origin/main"
LOGGED_COST = "validation.baseline.total_cost"


@dataclass(frozen=True)
class PromotionResult:
    """The refusal says why some gates could not be measured."""

    attempt_id: str
    candidate: ModelVersion | None
    report: GateReport
    refusal: str | None

    @property
    def promoted(self) -> bool:
        return self.report.passed


def _is_on_main(repository: Path, commit: str) -> bool | None:
    """None if git cannot tell, such as for a commit that it does not know."""
    try:
        Git(repository).merge_base("--is-ancestor", commit, MAIN)
    except GitCommandError as error:
        return False if error.status == 1 else None
    return True


def _decide(
    version: ModelVersion, validation: Examples
) -> tuple[str, NDArray[np.integer[Any]] | None]:
    """The digest of the stored files, and their decisions if they are the registered ones."""
    with stored_files(version) as (folder, digest):
        if digest != version.digest:
            return digest, None
        model = mlflow.sklearn.load_model(str(folder))
        # A model trained without some features knows only the others.
        columns = Model.load(str(folder)).signature.inputs.input_names()
    scores = model.predict_proba(validation.features[columns])[:, 1].astype(np.float64)
    thresholds = DecisionThresholds(
        review=version.review_threshold, decline=version.decline_threshold
    )
    return digest, thresholds.decide(scores)


def _has_premises(version: ModelVersion, costs: CostAssumptions) -> bool:
    return asdict(version.cost_premises) == asdict(costs)


def _logged_cost(version: ModelVersion, costs: CostAssumptions) -> float | None:
    """None under other premises. The totals can still be equal, so comparing them is not enough."""
    if not _has_premises(version, costs):
        return None
    cost: float | None = mlflow.get_run(version.run_id).data.metrics.get(LOGGED_COST)
    return cost


def _compare(
    decisions: NDArray[np.integer[Any]],
    champion: ModelVersion,
    validation: Examples,
    costs: CostAssumptions,
    rules: PromotionRules,
) -> CostComparison:
    _, champion_decisions = _decide(champion, validation)
    if champion_decisions is None:
        raise VersionRefusedError(f"The files of version {champion.number} do not match its digest")
    return compare_costs(
        validation.labels,
        validation.amounts,
        validation.card_ids,
        candidate_decisions=decisions,
        champion_decisions=champion_decisions,
        assumptions=costs,
        resamples=rules.resamples,
        seed=rules.seed,
        confidence=rules.confidence,
    )


def _measure(
    candidate: ModelVersion | None,
    champion: ModelVersion | None,
    validation: Examples,
    current_checksums: dict[str, str],
    costs: CostAssumptions,
    rules: PromotionRules,
    repository: Path,
) -> Measurements:
    digest = decisions = None
    if candidate is not None:
        digest, decisions = _decide(candidate, validation)

    def cost_of(chosen: NDArray[np.integer[Any]]) -> CostBreakdown:
        return decision_cost(validation.labels, validation.amounts, chosen, costs)

    return Measurements(
        # The registry gives a version only for a finished official run.
        official_run=True if candidate else None,
        commit_on_main=_is_on_main(repository, candidate.git_commit) if candidate else None,
        data_checksums=candidate.data_checksums if candidate else None,
        current_data_checksums=current_checksums,
        registered_digest=candidate.digest if candidate else None,
        stored_digest=digest,
        logged_cost=_logged_cost(candidate, costs) if candidate else None,
        cost=None if decisions is None else cost_of(decisions),
        approve_all_cost=cost_of(np.full(validation.labels.size, Decision.APPROVE)),
        has_champion=champion is not None,
        comparison=(
            None
            if champion is None or decisions is None
            else _compare(decisions, champion, validation, costs, rules)
        ),
    )


def promote(
    run_id: str,
    *,
    splits: Path,
    costs: CostAssumptions,
    rules: PromotionRules,
    repository: Path = Path(),
) -> PromotionResult:
    """Record the attempt, and move the champion only if every gate passed.

    Both models are measured with `costs`, the approved premises, and a candidate trained for
    other ones is blocked.
    """
    commit = str(Git(repository).rev_parse("HEAD"))
    require_reviewed_code(repository, commit)
    current_checksums = declared_checksums(splits)
    data = load_training_data(splits, include_test=False)
    if not data.checksums.items() <= current_checksums.items():
        raise TrainingDataError(f"{splits} changed while it was read")

    refusal = None
    candidate = None
    with open_attempt(run_id, commit) as attempt_id:
        champion = current_champion()
        try:
            candidate = register_model(run_id)
        except VersionRefusedError as error:
            refusal = str(error)
        else:
            if not _has_premises(candidate, costs):
                refusal = "The run was trained for other cost premises"
        measured = _measure(
            candidate,
            champion,
            data.splits[VALIDATION],
            current_checksums,
            costs,
            rules,
            repository,
        )
        report = evaluate_gates(measured, rules)
        save_report(
            attempt_id,
            candidate=candidate,
            champion=champion,
            gates=[asdict(result) for result in report.results],
            details={
                "refusal": refusal,
                "rules": asdict(rules),
                "cost_premises": asdict(costs),
                "comparison": asdict(measured.comparison) if measured.comparison else None,
            },
        )
    if report.passed and candidate is not None:
        move_champion(attempt_id, candidate)
    return PromotionResult(attempt_id, candidate, report, refusal)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", help="official run of the candidate")
    parser.add_argument("--splits", type=Path, default=DEFAULT_SPLITS)
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        # The current folder can have other settings, and only the ones of the root were reviewed.
        root = Path(Git(Path()).rev_parse("--show-toplevel"))
        result = promote(
            arguments.run_id,
            splits=arguments.splits,
            costs=load_config(root / DEFAULT_CONFIG).costs,
            rules=load_rules(root / RULES),
        )
    except (
        OfficialRunError,
        PromotionRefusedError,
        TrackingUnavailableError,
        TrainingDataError,
        VersionRefusedError,
    ) as error:
        logger.error("%s", error)
        sys.exit(1)
    if result.refusal:
        logger.info("Not measured: %s", result.refusal)
    for gate in result.report.results:
        logger.info("%s %s: %s", "pass " if gate.passed else "BLOCK", gate.gate, gate.reason)
    if not result.promoted or result.candidate is None:
        logger.error("Blocked, the champion did not change. Attempt %s", result.attempt_id)
        sys.exit(1)
    logger.info(
        "Version %d is the champion. Attempt %s", result.candidate.number, result.attempt_id
    )


if __name__ == "__main__":
    main()
