"""Versions of the fraud model. Each one keeps where it came from and how to use its scores."""

import hashlib
import json
import math
import re
import tempfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass, fields
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any

# Turns the MLflow telemetry off, so it has to come before MLflow.
from fraud_platform.registry.server import OFFICIAL_EXPERIMENT, connect

# isort: split
import mlflow
import yaml
from mlflow import MlflowClient
from mlflow.entities import LoggedModel, LoggedModelStatus, Run
from mlflow.exceptions import MlflowException

MODEL_NAME = "fraud-model"
# Files and names that training writes in each run.
IDENTITY_FILE = "identity.json"
SENSITIVITY_FILE = "files/validation_sensitivity.json"
BASELINE = "baseline"
BASELINE_METRICS = f"validation.{BASELINE}."
COMMIT_OF_RUN = "mlflow.source.git.commit"
# Used by the runs and by the versions.
CHECKSUM = "data.sha256."
PREMISE = "cost."
# Used only by the versions.
DIGEST = "model.sha256"
RUN_ID = "run_id"
COMMIT = "git_commit"
REVIEW = "threshold.review"
DECLINE = "threshold.decline"
# Seconds for a version to be ready. MLflow waits five minutes.
CREATION_TIMEOUT = 60


class VersionRefusedError(RuntimeError):
    """The run or the version cannot be trusted as a model version."""


@dataclass(frozen=True, kw_only=True)
class CostPremises:
    """The simulated costs of ADR-004 that the thresholds were chosen for."""

    missed_fraud_loss_share: float
    review_cost: float
    declined_good_cost: float
    review_catch_share: float


@dataclass(frozen=True, kw_only=True)
class ModelVersion:
    """A threshold of infinity means that the decision is off."""

    name: str
    number: int
    digest: str
    run_id: str
    git_commit: str
    data_checksums: Mapping[str, str]
    review_threshold: float
    decline_threshold: float
    cost_premises: CostPremises


@contextmanager
def _known(what: str) -> Iterator[None]:
    try:
        yield
    except MlflowException as error:
        if error.error_code not in ("RESOURCE_DOES_NOT_EXIST", "INVALID_PARAMETER_VALUE"):
            raise
        raise VersionRefusedError(f"{what} does not exist") from error


def _number(values: Mapping[str, str], key: str) -> float:
    try:
        return float(values[key])
    except (KeyError, ValueError):
        raise VersionRefusedError(f"{key} is missing or is not a number") from None


def _commit(values: Mapping[str, str], key: str) -> str:
    commit = values.get(key, "")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise VersionRefusedError(f"There is no valid commit in {key}")
    return commit


def _checksums(values: Mapping[str, str]) -> dict[str, str]:
    checksums = {
        key.removeprefix(CHECKSUM): value
        for key, value in values.items()
        if key.startswith(CHECKSUM)
    }
    if not checksums or not all(re.fullmatch(r"[0-9a-f]{64}", sha) for sha in checksums.values()):
        raise VersionRefusedError("A data checksum is missing or is not a SHA-256")
    return checksums


def _premises(values: Mapping[str, str]) -> CostPremises:
    expected = {PREMISE + field.name for field in fields(CostPremises)}
    found = {key for key in values if key.startswith(PREMISE)}
    if found != expected:
        raise VersionRefusedError(
            f"The cost premises must be {sorted(expected)}, and not {sorted(found)}"
        )
    premises = {field.name: _number(values, PREMISE + field.name) for field in fields(CostPremises)}
    for name, value in premises.items():
        if not 0 <= value < math.inf:
            raise VersionRefusedError(f"{name} must be finite and not negative")
    return CostPremises(**premises)


def _require_order(review: float, decline: float) -> None:
    # Written so that NaN is refused. Scores never pass 1, and infinity turns a decision off.
    if not 0 <= review <= decline or any(1 < limit < math.inf for limit in (review, decline)):
        raise VersionRefusedError(
            f"The thresholds {review} and {decline} must be in order, and from 0 to 1 or off"
        )


def _official_run(client: MlflowClient, run_id: str) -> Run:
    with _known(f"Run {run_id}"):
        run = client.get_run(run_id)
    if run.info.lifecycle_stage != "active":
        raise VersionRefusedError(f"Run {run_id} was deleted")
    experiment = client.get_experiment(run.info.experiment_id).name
    if experiment != OFFICIAL_EXPERIMENT:
        raise VersionRefusedError(f"Run {run_id} is in the experiment {experiment}")
    if run.data.tags.get("run_type") != "official":
        raise VersionRefusedError(f"Run {run_id} is not an official run")
    if run.info.status != "FINISHED":
        raise VersionRefusedError(f"Run {run_id} is {run.info.status} and not FINISHED")
    return run


def _only_model(client: MlflowClient, run: Run) -> LoggedModel:
    models = client.search_logged_models(
        [run.info.experiment_id], f"source_run_id = '{run.info.run_id}'"
    )
    if len(models) != 1:
        raise VersionRefusedError(f"Run {run.info.run_id} has {len(models)} models and not 1")
    if models[0].status != LoggedModelStatus.READY:
        raise VersionRefusedError(f"The model of run {run.info.run_id} is {models[0].status}")
    return models[0]


def _read_json(client: MlflowClient, run_id: str, path: str) -> object:
    folder = PurePosixPath(path).parent.as_posix()
    listed = client.list_artifacts(run_id, None if folder == "." else folder)
    if path not in [file.path for file in listed]:
        raise VersionRefusedError(f"Run {run_id} has no {path}")
    with tempfile.TemporaryDirectory() as target:
        content = Path(client.download_artifacts(run_id, path, target)).read_bytes()
    try:
        return json.loads(content)
    except ValueError:
        raise VersionRefusedError(f"{path} of run {run_id} is not valid JSON") from None


def _require_same_identity(client: MlflowClient, run: Run) -> None:
    """Tags can be edited or removed later, so they must match the file saved with the run."""
    identity = _read_json(client, run.info.run_id, IDENTITY_FILE)
    tags = {
        "git_commit": _commit(run.data.tags, COMMIT_OF_RUN),
        "data_checksums": _checksums(run.data.tags),
    }
    if not isinstance(identity, dict) or any(identity.get(key) != tags[key] for key in tags):
        raise VersionRefusedError(
            f"The commit or the checksums of run {run.info.run_id} differ from its identity file"
        )


def _baseline(client: MlflowClient, run_id: str) -> dict[str, Any]:
    report = _read_json(client, run_id, SENSITIVITY_FILE)
    rows = [
        row
        for row in (report if isinstance(report, list) else [])
        if isinstance(row, dict) and row.get("scenario") == BASELINE
    ]
    if len(rows) != 1:
        raise VersionRefusedError(f"{SENSITIVITY_FILE} of run {run_id} needs one {BASELINE}")
    return rows[0]


def _threshold(baseline: Mapping[str, Any], metrics: Mapping[str, float], name: str) -> float:
    """Training logs no metric for a decision that is off, and only the report says so."""
    if name not in baseline:
        raise VersionRefusedError(f"The report has no {name}")
    reported, metric = baseline[name], metrics.get(BASELINE_METRICS + name)
    if reported != metric:
        raise VersionRefusedError(f"{name} is {reported} in the report and {metric} in the metrics")
    return math.inf if metric is None else metric


def _tags_from_run(client: MlflowClient, run: Run) -> dict[str, str]:
    _require_same_identity(client, run)
    baseline = _baseline(client, run.info.run_id)
    premises = asdict(_premises(run.data.params))
    for name, value in premises.items():
        if baseline.get(name) != value:
            raise VersionRefusedError(f"{name} differs between the report and the parameters")
    review, decline = (
        _threshold(baseline, run.data.metrics, name)
        for name in ("review_threshold", "decline_threshold")
    )
    _require_order(review, decline)
    return {
        RUN_ID: run.info.run_id,
        COMMIT: _commit(run.data.tags, COMMIT_OF_RUN),
        **{CHECKSUM + name: value for name, value in _checksums(run.data.tags).items()},
        # The shortest text that gives exactly the same float back.
        REVIEW: repr(review),
        DECLINE: repr(decline),
        **{PREMISE + name: repr(value) for name, value in premises.items()},
    }


def _digest(folder: Path) -> str:
    """SHA-256 of the path and the content of each file, in the order of the path as text."""
    files = {
        path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file()
    }
    total = hashlib.sha256()
    for name in sorted(files):
        # Both parts have a fixed size, so bytes cannot move from the name to the content.
        total.update(hashlib.sha256(name.encode()).digest())
        with files[name].open("rb") as content:
            total.update(hashlib.file_digest(content, "sha256").digest())
    return total.hexdigest()


def _require_model_file(folder: Path) -> None:
    """MLflow describes the model in one file and keeps the model itself in another."""
    try:
        description = yaml.safe_load((folder / "MLmodel").read_bytes())
        complete = (folder / description["flavors"]["sklearn"]["pickled_model"]).is_file()
    except (OSError, yaml.YAMLError, KeyError, TypeError):
        complete = False
    if not complete:
        raise VersionRefusedError("The model file or its description is missing")


@contextmanager
def _download(location: str) -> Iterator[Path]:
    """Uses the storage location, because downloads by version get an extra file from MLflow."""
    if not mlflow.artifacts.list_artifacts(artifact_uri=location):
        raise VersionRefusedError("The model has no files")
    with tempfile.TemporaryDirectory() as target:
        folder = Path(mlflow.artifacts.download_artifacts(artifact_uri=location, dst_path=target))
        _require_model_file(folder)
        yield folder


def _stored_digest(location: str) -> str:
    with _download(location) as folder:
        return _digest(folder)


def _numbers(client: MlflowClient, run_id: str) -> list[int]:
    found = client.search_model_versions(f"name = '{MODEL_NAME}' and run_id = '{run_id}'")
    return [int(version.version) for version in found]


def _create(client: MlflowClient, model: LoggedModel, tags: Mapping[str, str]) -> None:
    try:
        client.create_registered_model(MODEL_NAME)
    except MlflowException as error:
        if error.error_code != "RESOURCE_ALREADY_EXISTS":
            raise
    client.create_model_version(
        MODEL_NAME,
        model.model_uri,
        tags[RUN_ID],
        tags=dict(tags),
        await_creation_for=CREATION_TIMEOUT,
        model_id=model.model_id,
    )


def _require_same_origin(client: MlflowClient, number: int, tags: Mapping[str, str]) -> None:
    """Tags of a version can be edited, so they must still be what its run gives."""
    expected = _tags_from_run(client, _official_run(client, tags[RUN_ID]))
    found = {
        key: value
        for key, value in tags.items()
        if key in expected or key.startswith((CHECKSUM, PREMISE))
    }
    changed = sorted({key for key, _ in found.items() ^ expected.items()})
    if changed:
        raise VersionRefusedError(f"Version {number} differs from its run in {changed}")


def _read(client: MlflowClient, number: int) -> ModelVersion:
    with _known(f"Version {number} of {MODEL_NAME}"):
        stored = client.get_model_version(MODEL_NAME, str(number))
    tags = stored.tags
    if not stored.run_id or tags.get(RUN_ID) != stored.run_id:
        raise VersionRefusedError(f"Version {number} does not say which run it came from")
    review, decline = _number(tags, REVIEW), _number(tags, DECLINE)
    _require_order(review, decline)
    version = ModelVersion(
        name=MODEL_NAME,
        number=number,
        digest=tags.get(DIGEST, ""),
        run_id=stored.run_id,
        git_commit=_commit(tags, COMMIT),
        data_checksums=MappingProxyType(_checksums(tags)),
        review_threshold=review,
        decline_threshold=decline,
        cost_premises=_premises(tags),
    )
    _require_same_origin(client, number, tags)
    location = client.get_model_version_download_uri(MODEL_NAME, str(number))
    if _stored_digest(location) != version.digest:
        raise VersionRefusedError(f"The files of version {number} do not match its digest")
    return version


def _connect() -> MlflowClient:
    uri = connect()
    # Both are given, because another registry can be set outside.
    return MlflowClient(uri, uri)


def register_model(run_id: str) -> ModelVersion:
    """Create the version of an official run, or return the one it already has."""
    client = _connect()
    run = _official_run(client, run_id)
    model = _only_model(client, run)
    tags = _tags_from_run(client, run)
    if not _numbers(client, run_id):
        _create(client, model, {DIGEST: _stored_digest(model.artifact_location), **tags})
    # MLflow accepts two versions of one run, so two registrations at once agree on the first.
    return _read(client, min(_numbers(client, run_id)))


def read_version(number: int) -> ModelVersion:
    """Refuses a version that differs from its run, or whose files changed since registration."""
    return _read(_connect(), number)


@contextmanager
def stored_files(version: ModelVersion) -> Iterator[tuple[Path, str]]:
    """A temporary copy of the files and its digest, so that what is loaded is what was checked."""
    location = _connect().get_model_version_download_uri(version.name, str(version.number))
    with _download(location) as folder:
        yield folder, _digest(folder)
