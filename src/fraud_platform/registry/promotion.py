"""The champion and the record of every attempt to replace it, see ADR-012."""

import json
import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

# Turns the MLflow telemetry off, so it has to come before MLflow.
from fraud_platform.registry.versions import (
    COMMIT_OF_RUN,
    MODEL_NAME,
    ModelVersion,
    _connect,
    _known,
    _read_json,
    read_version,
)

# isort: split
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

logger = logging.getLogger(__name__)

CHAMPION = "champion"
PROMOTION_EXPERIMENT = "fraud-promotion"
REPORT_FILE = "promotion.json"
# Tag of a version with the attempt that approved it.
APPROVED_BY = "promotion.attempt"
# The gates of ADR-012. This module cannot import them, and a test keeps both lists equal.
REQUIRED_GATES = (
    "origin.official_run",
    "origin.commit_on_main",
    "origin.data",
    "integrity.files",
    "integrity.cost",
    "useful.cost",
    "not_worse.cost",
    "not_worse.interval",
)


class PromotionRefusedError(RuntimeError):
    """The champion was not changed, because the record of the attempt does not allow it."""


def champion_number(client: MlflowClient) -> int | None:
    try:
        aliases = client.get_registered_model(MODEL_NAME).aliases
    except MlflowException as error:
        # Any other error must stop the promotion, or the candidate would pass as the first one.
        if error.error_code != "RESOURCE_DOES_NOT_EXIST":
            raise
        return None
    return int(aliases[CHAMPION]) if CHAMPION in aliases else None


def _experiment(client: MlflowClient) -> str:
    found = client.get_experiment_by_name(PROMOTION_EXPERIMENT)
    return str(found.experiment_id if found else client.create_experiment(PROMOTION_EXPERIMENT))


@contextmanager
def open_attempt(model_run_id: str, git_commit: str) -> Iterator[str]:
    """Give the id of a new attempt, and close it as finished or failed."""
    client = _connect()
    attempt_id: str = client.create_run(
        _experiment(client),
        tags={
            "candidate.run_id": model_run_id,
            COMMIT_OF_RUN: git_commit,
            "mlflow.user": "not recorded",
            "mlflow.source.name": "fraud_platform.training.promotion",
        },
    ).info.run_id
    try:
        yield attempt_id
        client.set_terminated(attempt_id, "FINISHED")
    except BaseException:
        try:
            client.set_terminated(attempt_id, "FAILED")
        except Exception:
            logger.warning("Attempt %s could not be marked as failed", attempt_id)
        raise


def _describe(version: ModelVersion | None) -> dict[str, Any] | None:
    if version is None:
        return None
    return {
        "version": version.number,
        "digest": version.digest,
        "run_id": version.run_id,
        "git_commit": version.git_commit,
        "data_checksums": dict(version.data_checksums),
        # As text, because JSON has no infinity.
        "review_threshold": repr(version.review_threshold),
        "decline_threshold": repr(version.decline_threshold),
    }


def _all_passed(gates: object) -> bool:
    return (
        isinstance(gates, list)
        and all(isinstance(gate, dict) and gate.get("passed") is True for gate in gates)
        and [gate.get("gate") for gate in gates] == list(REQUIRED_GATES)
    )


def save_report(
    attempt_id: str,
    *,
    candidate: ModelVersion | None,
    champion: ModelVersion | None,
    gates: Sequence[Mapping[str, Any]],
    details: Mapping[str, Any],
) -> None:
    """The candidate is None when its run was refused as a version."""
    client = _connect()
    report = {
        "candidate": _describe(candidate),
        "champion": _describe(champion),
        "gates": [dict(gate) for gate in gates],
        "details": dict(details),
    }
    client.log_text(attempt_id, json.dumps(report, indent=2, allow_nan=False), REPORT_FILE)
    tags = {
        "result": "passed" if _all_passed(report["gates"]) else "blocked",
        "candidate.version": str(candidate.number) if candidate else "none",
        "champion.version": str(champion.number) if champion else "none",
    }
    for name, value in tags.items():
        client.set_tag(attempt_id, name, value)


def approved_report(
    client: MlflowClient, attempt_id: str, candidate: ModelVersion
) -> dict[str, Any]:
    """The stored record of the attempt, refused unless it approves this version."""
    with _known(f"Attempt {attempt_id}"):
        run = client.get_run(attempt_id)
    experiment = client.get_experiment(run.info.experiment_id).name
    if experiment != PROMOTION_EXPERIMENT or run.info.lifecycle_stage != "active":
        raise PromotionRefusedError(f"Run {attempt_id} is not a promotion attempt")
    if run.info.status != "FINISHED":
        raise PromotionRefusedError(f"Attempt {attempt_id} is {run.info.status} and not FINISHED")
    report = _read_json(client, attempt_id, REPORT_FILE)
    if not isinstance(report, dict) or not _all_passed(report.get("gates")):
        raise PromotionRefusedError(f"Attempt {attempt_id} did not pass every gate")
    if report.get("candidate") != _describe(candidate):
        raise PromotionRefusedError(f"Attempt {attempt_id} is about another candidate")
    return report


def move_champion(attempt_id: str, candidate: ModelVersion) -> None:
    """The alias is the last thing to change, so a failure before it keeps the champion."""
    client = _connect()
    champion = approved_report(client, attempt_id, candidate)["champion"]
    compared = None if champion is None else int(champion["version"])
    # MLflow cannot do this check and the change in one step, so two promotions at once can still
    # get past it.
    current = champion_number(client)
    if current != compared:
        raise PromotionRefusedError(
            f"The champion changed from version {compared} to {current} during the attempt"
        )
    if read_version(candidate.number) != candidate:
        raise PromotionRefusedError(f"Version {candidate.number} changed during the attempt")
    client.set_model_version_tag(MODEL_NAME, str(candidate.number), APPROVED_BY, attempt_id)
    try:
        client.set_registered_model_alias(MODEL_NAME, CHAMPION, str(candidate.number))
    except MlflowException:
        # The server can move the alias and lose the answer.
        if champion_number(client) != candidate.number:
            raise
