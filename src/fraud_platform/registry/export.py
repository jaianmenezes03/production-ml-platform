"""Write the recorded results to one file for the console, see ADR-013. MLflow is only read."""

import argparse
import json
import logging
import math
import os
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Turns the MLflow telemetry off, so it has to come before MLflow.
from fraud_platform.registry.champion import current_champion
from fraud_platform.registry.promotion import (
    PROMOTION_EXPERIMENT,
    REPORT_FILE,
    REQUIRED_GATES,
    PromotionRefusedError,
    _all_passed,
)
from fraud_platform.registry.server import OFFICIAL_EXPERIMENT, TrackingUnavailableError
from fraud_platform.registry.versions import (
    COMMIT_OF_RUN,
    IDENTITY_FILE,
    MODEL_NAME,
    VersionRefusedError,
    _commit,
    _connect,
    _read_json,
    _require_same_identity,
    read_version,
)

# isort: split
from mlflow import MlflowClient
from mlflow.entities import Run

logger = logging.getLogger(__name__)

DEFAULT_MANIFEST = Path("data/processed/sparkov/manifest.json")
DEFAULT_OUTPUT = Path("frontend/src/evidence/history.json")
# Marks a file as written here, so that no other file is replaced.
KIND = "fraud-platform-history"
SCHEMA_VERSION = 1
PAGE = 200
OFF = "off"
METRICS = ("pr_auc", "roc_auc", "brier")
THRESHOLDS = ("review_threshold", "decline_threshold")
SCENARIO_FIELDS = {
    "scenario",
    "missed_fraud_loss_share",
    "review_cost",
    "declined_good_cost",
    "review_catch_share",
    *THRESHOLDS,
    "transactions",
    "total_cost",
    "fraud_loss",
    "false_declines",
    "reviews",
    "approve_all_cost",
}
GATE_FIELDS = {"gate", "passed", "value", "limit", "reason"}
SPLIT_FIELDS = {"rows", "frauds", "first_timestamp", "last_timestamp", "sha256"}
# Each group of rows that training measures, and the split it comes from.
GROUPS = {"validation": "validation", "test": "test", "validation_mixed_cards": "validation"}


class ExportRefusedError(RuntimeError):
    """The records do not agree with each other, so nothing was written."""


def _time(milliseconds: int | None) -> str | None:
    if milliseconds is None:
        return None
    moment = datetime.fromtimestamp(milliseconds / 1000, UTC)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _runs(client: MlflowClient, experiment: str) -> list[Run]:
    found = client.get_experiment_by_name(experiment)
    if found is None:
        return []
    runs: list[Run] = []
    token = None
    while True:
        page = client.search_runs([found.experiment_id], max_results=PAGE, page_token=token)
        runs += page
        token = page.token
        if not token:
            return sorted(runs, key=lambda run: (run.info.start_time, run.info.run_id))


def read_manifest(path: Path) -> dict[str, dict[str, Any]]:
    try:
        manifest = json.loads(path.read_bytes())
    except (OSError, ValueError) as error:
        raise ExportRefusedError(f"{path} cannot be read as the manifest of the splits") from error
    splits = manifest if isinstance(manifest, dict) else {}
    for name in GROUPS.values():
        if not isinstance(splits.get(name), dict) or not SPLIT_FIELDS.issubset(splits[name]):
            raise ExportRefusedError(f"{path} does not describe the {name} split")
    return splits


def _cost_reduction(total: float, approve_all: float) -> float | None:
    """The share of the cost of approving everything that is saved. Below zero, it costs more."""
    return 1 - total / approve_all if approve_all else None


def _scenarios(run: Run, group: str, report: object) -> list[dict[str, Any]]:
    """The rows of the report, refused unless each number is also the metric of the run."""
    rows = report if isinstance(report, list) else []
    if not rows or any(not isinstance(row, dict) or row.keys() != SCENARIO_FIELDS for row in rows):
        raise ExportRefusedError(f"The {group} costs of run {run.info.run_id} are not complete")
    result = []
    for row in rows:
        prefix = f"{group}.{row['scenario'].replace('=', '_')}"
        for name in sorted(SCENARIO_FIELDS - {"scenario"}):
            # A decision that is off has neither a number in the report nor a metric.
            may_be_off = name in THRESHOLDS
            metric = run.data.metrics.get(f"{prefix}.{name}")
            if row[name] != metric or (metric is None and not may_be_off):
                raise ExportRefusedError(
                    f"{prefix}.{name} of run {run.info.run_id} differs from its report"
                )
        off = {name: OFF for name in THRESHOLDS if row[name] is None}
        reduction = _cost_reduction(row["total_cost"], row["approve_all_cost"])
        result.append({**row, **off, "cost_reduction": reduction})
    return result


def _interval(run: Run, name: str) -> dict[str, float]:
    keys = {"estimate": name, "lower": f"{name}_lower", "upper": f"{name}_upper"}
    missing = [key for key in keys.values() if key not in run.data.metrics]
    if missing:
        raise ExportRefusedError(f"Run {run.info.run_id} has no {', '.join(missing)}")
    return {part: run.data.metrics[key] for part, key in keys.items()}


def _evaluation(
    run: Run,
    group: str,
    report: object,
    identity: Mapping[str, Any],
    manifest: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    split = manifest[GROUPS[group]]
    if identity["data_checksums"].get(f"{GROUPS[group]}.parquet") != split["sha256"]:
        raise ExportRefusedError(
            f"The {group} rows of run {run.info.run_id} are not the ones in the manifest"
        )
    counts = {"rows": identity["rows"][group], "frauds": identity["frauds"][group]}
    if group in manifest and any(split[key] != count for key, count in counts.items()):
        raise ExportRefusedError(
            f"The {group} counts of run {run.info.run_id} differ from the manifest"
        )
    return {
        **counts,
        "split_period": {
            "first_timestamp": split["first_timestamp"],
            "last_timestamp": split["last_timestamp"],
        },
        "metrics": {name: _interval(run, f"{group}.{name}") for name in METRICS},
        "scenarios": _scenarios(run, group, report),
    }


def _require_same_settings(run: Run, identity: Mapping[str, Any]) -> None:
    """MLflow keeps the settings as text, and the file has them with their types."""
    settings = {
        **identity["parameters"],
        "seed": identity["seed"],
        **{f"rows.{name}": count for name, count in identity["rows"].items()},
        **{f"frauds.{name}": count for name, count in identity["frauds"].items()},
    }
    if {name: str(value) for name, value in settings.items()} != run.data.params:
        raise ExportRefusedError(
            f"The settings of run {run.info.run_id} differ from its identity file"
        )


def _training_run(
    client: MlflowClient, run: Run, manifest: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    run_id = run.info.run_id
    _require_same_identity(client, run)
    identity: Any = _read_json(client, run_id, IDENTITY_FILE)
    measured = [
        group for group in GROUPS if any(key.startswith(f"{group}.") for key in run.data.metrics)
    ]
    if "validation" not in measured:
        raise ExportRefusedError(f"Run {run_id} has no validation results")
    selected = run.data.metrics.get("selected")
    try:
        _require_same_settings(run, identity)
        parameters = identity["parameters"]
        return {
            "run_id": run_id,
            "started_at": _time(run.info.start_time),
            "ended_at": _time(run.info.end_time),
            "git_commit": identity["git_commit"],
            "data_checksums": identity["data_checksums"],
            "model": parameters["model"],
            # Only the runs of the simulator study have one.
            "variant": parameters.get("variant"),
            # None for a run that was not part of a selection.
            "selected": None if selected is None else selected == 1,
            "seed": identity["seed"],
            "parameters": parameters,
            "features": identity["feature_names"],
            "evaluations": {
                group: _evaluation(
                    run,
                    group,
                    _read_json(client, run_id, f"files/{group}_sensitivity.json"),
                    identity,
                    manifest,
                )
                for group in measured
            },
        }
    except (KeyError, TypeError) as error:
        raise ExportRefusedError(f"The identity file of run {run_id} is not complete") from error


def _add_repetitions(runs: Sequence[dict[str, Any]]) -> None:
    """Point each run to the newest later one with the same settings and training data."""

    def settings(run: Mapping[str, Any]) -> tuple[Any, ...]:
        return run["parameters"], run["seed"], run["data_checksums"].get("train.parquet")

    for position, run in enumerate(runs):
        later = [other for other in runs[position + 1 :] if settings(other) == settings(run)]
        run["repeated_by"] = later[-1]["run_id"] if later else None


def _threshold(value: object) -> float | str:
    # Versions and reports keep the threshold as text, because JSON has no infinity.
    number = float(str(value))
    return OFF if math.isinf(number) else number


def _described(version: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if version is None:
        return None
    return {**version, **{name: _threshold(version[name]) for name in THRESHOLDS}}


def _versions(client: MlflowClient) -> list[dict[str, Any]]:
    result = []
    found = client.search_model_versions(f"name = '{MODEL_NAME}'")
    for number in sorted(int(version.version) for version in found):
        version = read_version(number)
        stored = client.get_model_version(MODEL_NAME, str(number))
        result.append(
            {
                "version": number,
                "created_at": _time(stored.creation_timestamp),
                "digest": version.digest,
                "run_id": version.run_id,
                "git_commit": version.git_commit,
                "data_checksums": dict(version.data_checksums),
                "review_threshold": _threshold(version.review_threshold),
                "decline_threshold": _threshold(version.decline_threshold),
                "cost_premises": asdict(version.cost_premises),
            }
        )
    return result


def _report(client: MlflowClient, run: Run) -> dict[str, Any] | None:
    """None if the attempt stopped before its report was saved."""
    attempt_id = run.info.run_id
    if REPORT_FILE not in [file.path for file in client.list_artifacts(attempt_id)]:
        return None
    report: Any = _read_json(client, attempt_id, REPORT_FILE)
    try:
        gates = report["gates"]
        names = [gate.get("gate") for gate in gates]
        if names != list(REQUIRED_GATES) or any(gate.keys() != GATE_FIELDS for gate in gates):
            raise ExportRefusedError(f"The gates of attempt {attempt_id} are not complete")
        result = "passed" if _all_passed(gates) else "blocked"
        details = report["details"]
        exported = {
            "result": result,
            "candidate": _described(report["candidate"]),
            "champion": _described(report["champion"]),
            "gates": gates,
            "refusal": details["refusal"],
            "rules": details["rules"],
            "cost_premises": details["cost_premises"],
            "comparison": details["comparison"],
        }
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise ExportRefusedError(f"The report of attempt {attempt_id} is not complete") from error
    # The tags come after the report, so an attempt that stopped between them has none.
    if run.data.tags.get("result", result) != result:
        raise ExportRefusedError(f"The result of attempt {attempt_id} differs from its gates")
    for role in ("candidate", "champion"):
        number = str(report[role]["version"]) if report[role] else "none"
        if run.data.tags.get(f"{role}.version", number) != number:
            raise ExportRefusedError(f"The {role} of attempt {attempt_id} differs from its report")
    return exported


def _attempt(client: MlflowClient, run: Run) -> dict[str, Any]:
    report = _report(client, run)
    candidate = run.data.tags.get("candidate.run_id")
    if report and report["candidate"] and report["candidate"]["run_id"] != candidate:
        raise ExportRefusedError(
            f"The candidate of attempt {run.info.run_id} differs from its report"
        )
    return {
        "attempt_id": run.info.run_id,
        "started_at": _time(run.info.start_time),
        "ended_at": _time(run.info.end_time),
        "status": run.info.status,
        "git_commit": _commit(run.data.tags, COMMIT_OF_RUN),
        "candidate_run_id": candidate,
        "report": report,
    }


def build_history(manifest: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Every finished official run, every version and every attempt, from the oldest."""
    client = _connect()
    runs = [
        _training_run(client, run, manifest)
        for run in _runs(client, OFFICIAL_EXPERIMENT)
        if run.data.tags.get("run_type") == "official" and run.info.status == "FINISHED"
    ]
    if not runs:
        raise ExportRefusedError("The MLflow server has no finished official run")
    _add_repetitions(runs)
    versions = _versions(client)
    champion = current_champion()
    attempts = [_attempt(client, run) for run in _runs(client, PROMOTION_EXPERIMENT)]
    # All in the same format and in UTC, so the order of the text is the order in time.
    moments = [
        *(run["ended_at"] for run in runs),
        *(version["created_at"] for version in versions),
        *(attempt["ended_at"] or attempt["started_at"] for attempt in attempts),
    ]
    return {
        "kind": KIND,
        "schema_version": SCHEMA_VERSION,
        # The time of the export is left out, so that the same records give the same file.
        "newest_record_at": max(moments),
        "model_name": MODEL_NAME,
        "experiments": {"training": OFFICIAL_EXPERIMENT, "promotion": PROMOTION_EXPERIMENT},
        "champion": (
            {"version": champion.version.number, "attempt_id": champion.attempt_id}
            if champion
            else None
        ),
        "versions": versions,
        "attempts": attempts,
        "runs": runs,
    }


def _require_own_file(path: Path, kind: str) -> None:
    if not path.exists():
        return
    try:
        current = json.loads(path.read_bytes())
    except (OSError, ValueError):
        current = None
    if not isinstance(current, dict) or current.get("kind") != kind:
        raise ExportRefusedError(f"{path} was not written by this command and stays as it is")


def write_history(history: Mapping[str, Any], path: Path) -> None:
    """Replaces an older export in one step, so a failure never leaves half a file."""
    _require_own_file(path, history["kind"])
    text = json.dumps(history, indent=2, allow_nan=False, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".history-", suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        history = build_history(read_manifest(arguments.manifest))
        write_history(history, arguments.output)
    except (
        ExportRefusedError,
        PromotionRefusedError,
        TrackingUnavailableError,
        VersionRefusedError,
    ) as error:
        logger.error("%s", error)
        sys.exit(1)
    logger.info(
        "%d runs, %d versions and %d attempts in %s",
        len(history["runs"]),
        len(history["versions"]),
        len(history["attempts"]),
        arguments.output,
    )


if __name__ == "__main__":
    main()
