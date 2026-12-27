import json
import logging
import math
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import FrozenInstanceError, dataclass, field, fields, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

import pytest
from mlflow import MlflowClient
from mlflow.exceptions import MlflowException
from training_data import ROWS, write_synthetic_splits

from fraud_platform.evaluation.cost import CostAssumptions
from fraud_platform.registry import server
from fraud_platform.registry.server import OFFICIAL_EXPERIMENT, TrackingUnavailableError
from fraud_platform.registry.versions import (
    MODEL_NAME,
    CostPremises,
    ModelVersion,
    VersionRefusedError,
    read_version,
    register_model,
)
from fraud_platform.training import tracking
from fraud_platform.training.config import BootstrapSettings, TrainingConfig
from fraud_platform.training.dataset import load_training_data
from fraud_platform.training.pipeline import train

pytestmark = pytest.mark.slow

OTHER_EXPERIMENT = "fraud-training-dev"
COMMIT = "c" * 40
CHECKSUMS = {"train.parquet": "a" * 64, "validation.parquet": "b" * 64}
# None of these has a short decimal form, so any rounding on the way shows up.
REVIEW = 0.008757670816967301
DECLINE = 0.1 + 0.2
PREMISES = {
    "missed_fraud_loss_share": 1.0,
    "review_cost": 10 / 3,
    "declined_good_cost": 15.0,
    "review_catch_share": 0.7999999999999999,
}
# The order by path text differs from the order by folder and from the order without case.
FILES = {
    "a/b": b"2",
    "a-b": b"1",
    "Z": b"line\r\n",
    "MLmodel": b"flavors: {sklearn: {pickled_model: Z}}\n",
}
# Calculated outside the project, with sha256sum and xxd.
DIGEST = "ca31099111b5e635c7652cdc5d342e385bd3005775dd39ba987d73f76a27d41b"


@dataclass(frozen=True)
class StoredRun:
    """What training leaves in MLflow. A tag, param or metric that is None is not written."""

    experiment: str = OFFICIAL_EXPERIMENT
    status: str = "FINISHED"
    tags: Mapping[str, str | None] = field(default_factory=dict)
    params: Mapping[str, str | None] = field(default_factory=dict)
    metrics: Mapping[str, float | None] = field(default_factory=dict)
    baseline: Mapping[str, Any] = field(default_factory=dict)
    # The text of a file, or None to leave it out. The default is what training writes.
    report: str | None = ""
    identity: str | None = ""
    models: tuple[str, ...] = ("READY",)
    files: Mapping[str, bytes] = field(default_factory=lambda: FILES)


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> str:
    root = tmp_path_factory.mktemp("mlflow")
    uri = f"sqlite:///{(root / 'mlflow.db').as_posix()}"
    client = MlflowClient(uri, uri)
    for name in (OFFICIAL_EXPERIMENT, OTHER_EXPERIMENT):
        client.create_experiment(name, (root / name).as_uri())
    return uri


@pytest.fixture(autouse=True)
def client(store: str, monkeypatch: pytest.MonkeyPatch) -> MlflowClient:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", store)
    for name in ("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "MLFLOW_HTTP_REQUEST_TIMEOUT"):
        # Set first, so that the value the code writes is removed after the test.
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    return MlflowClient(store, store)


def write_files(folder: Path, files: Mapping[str, bytes]) -> Path:
    for name, content in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return folder


@pytest.fixture
def save(client: MlflowClient, tmp_path: Path) -> Callable[[StoredRun], str]:
    def save_run(spec: StoredRun) -> str:
        experiment = client.get_experiment_by_name(spec.experiment)
        assert experiment is not None
        run_id: str = client.create_run(experiment.experiment_id).info.run_id
        baseline = {
            "scenario": "baseline",
            **PREMISES,
            "review_threshold": REVIEW,
            "decline_threshold": DECLINE,
            **spec.baseline,
        }
        tags = {
            "run_type": "official",
            "mlflow.source.git.commit": COMMIT,
            **{f"data.sha256.{name}": value for name, value in CHECKSUMS.items()},
            **spec.tags,
        }
        params = {**{f"cost.{key}": str(value) for key, value in PREMISES.items()}, **spec.params}
        metrics = {
            "validation.baseline.review_threshold": REVIEW,
            "validation.baseline.decline_threshold": DECLINE,
            **spec.metrics,
        }
        for key, tag in tags.items():
            if tag is not None:
                client.set_tag(run_id, key, tag)
        for key, param in params.items():
            if param is not None:
                client.log_param(run_id, key, param)
        for key, metric in metrics.items():
            if metric is not None:
                client.log_metric(run_id, key, metric)
        # Another scenario with other thresholds, which must never be taken for the baseline.
        other = {**baseline, "scenario": "review_cost=1", "review_threshold": 0.5}
        report = spec.report or json.dumps([other, baseline])
        identity = spec.identity or json.dumps({"git_commit": COMMIT, "data_checksums": CHECKSUMS})
        if spec.report is not None:
            client.log_text(run_id, report, "files/validation_sensitivity.json")
        if spec.identity is not None:
            client.log_text(run_id, identity, "identity.json")
        for number, status in enumerate(spec.models):
            model = client.create_logged_model(experiment.experiment_id, "model", run_id)
            folder = write_files(tmp_path / f"{run_id}-{number}", spec.files)
            client.log_model_artifacts(model.model_id, str(folder))
            if status != "PENDING":
                client.finalize_logged_model(model.model_id, "READY")
        if spec.status != "RUNNING":
            client.set_terminated(run_id, spec.status)
        return run_id

    return save_run


def versions_of(client: MlflowClient, run_id: str) -> list[int]:
    found = client.search_model_versions(f"name = '{MODEL_NAME}' and run_id = '{run_id}'")
    return [int(version.version) for version in found]


def model_folder(client: MlflowClient, version: ModelVersion) -> Path:
    uri = client.get_model_version_download_uri(MODEL_NAME, str(version.number))
    return Path(uri.removeprefix("file:///" if os.name == "nt" else "file://"))


def test_version_holds_the_origin_and_the_exact_numbers(
    client: MlflowClient, save: Callable[[StoredRun], str]
) -> None:
    run_id = save(StoredRun())
    version = register_model(run_id)

    assert version == ModelVersion(
        name="fraud-model",
        number=versions_of(client, run_id)[0],
        digest=DIGEST,
        run_id=run_id,
        git_commit=COMMIT,
        data_checksums=CHECKSUMS,
        review_threshold=REVIEW,
        decline_threshold=DECLINE,
        cost_premises=CostPremises(**PREMISES),
    )
    assert read_version(version.number) == version
    stored = client.get_model_version(MODEL_NAME, str(version.number))
    assert stored.run_id == run_id
    assert stored.tags == {
        "model.sha256": DIGEST,
        "run_id": run_id,
        "git_commit": COMMIT,
        "data.sha256.train.parquet": "a" * 64,
        "data.sha256.validation.parquet": "b" * 64,
        "threshold.review": "0.008757670816967301",
        "threshold.decline": "0.30000000000000004",
        "cost.missed_fraud_loss_share": "1.0",
        "cost.review_cost": "3.3333333333333335",
        "cost.declined_good_cost": "15.0",
        "cost.review_catch_share": "0.7999999999999999",
    }
    assert not stored.aliases


def test_version_cannot_be_changed(save: Callable[[StoredRun], str]) -> None:
    version = register_model(save(StoredRun()))
    for part in (version, version.cost_premises):
        for name in [item.name for item in fields(part)]:
            with pytest.raises(FrozenInstanceError):
                setattr(part, name, None)
    with pytest.raises(TypeError):
        cast("dict[str, str]", version.data_checksums)["train.parquet"] = "d" * 64


def test_same_run_gives_the_same_version(
    client: MlflowClient, save: Callable[[StoredRun], str]
) -> None:
    run_id, other = save(StoredRun()), save(StoredRun())
    first, second = register_model(run_id), register_model(other)
    assert register_model(run_id) == first
    assert versions_of(client, run_id) == [first.number]
    assert second.number != first.number
    assert (second.run_id, second.digest) == (other, first.digest)


def test_two_registrations_at_once_agree_on_the_first_version(
    client: MlflowClient, save: Callable[[StoredRun], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = save(StoredRun())
    create: Callable[..., object] = MlflowClient.create_model_version

    def create_twice(*arguments: object, **options: object) -> object:
        create(*arguments, **options)
        return create(*arguments, **options)

    monkeypatch.setattr(MlflowClient, "create_model_version", create_twice)
    version = register_model(run_id)
    assert version.number == min(versions_of(client, run_id))
    assert register_model(run_id) == version


def test_unexpected_registry_error_stops_the_registration(
    client: MlflowClient, save: Callable[[StoredRun], str], monkeypatch: pytest.MonkeyPatch
) -> None:
    register_model(save(StoredRun()))
    run_id = save(StoredRun())

    def fail(*_: object) -> None:
        raise MlflowException("disk full")

    monkeypatch.setattr(MlflowClient, "create_registered_model", fail)
    with pytest.raises(MlflowException, match="disk full"):
        register_model(run_id)
    assert versions_of(client, run_id) == []


@pytest.mark.parametrize("off", [("decline",), ("review", "decline")])
def test_threshold_that_is_off_is_infinity(
    save: Callable[[StoredRun], str], off: tuple[str, ...]
) -> None:
    version = register_model(
        save(
            StoredRun(
                baseline={f"{name}_threshold": None for name in off},
                metrics={f"validation.baseline.{name}_threshold": None for name in off},
            )
        )
    )
    assert version.review_threshold == (math.inf if "review" in off else REVIEW)
    assert version.decline_threshold == math.inf
    assert read_version(version.number) == version


BASELINE = {**PREMISES, "review_threshold": REVIEW, "decline_threshold": DECLINE}
REVIEW_METRIC = "validation.baseline.review_threshold"
DECLINE_METRIC = "validation.baseline.decline_threshold"


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (StoredRun(experiment=OTHER_EXPERIMENT), "experiment"),
        (StoredRun(tags={"run_type": "development"}), "not an official run"),
        (StoredRun(tags={"run_type": None}), "not an official run"),
        (StoredRun(status="RUNNING"), "RUNNING"),
        (StoredRun(status="FAILED"), "FAILED"),
        (StoredRun(status="KILLED"), "KILLED"),
        (StoredRun(models=()), "0 models"),
        (StoredRun(models=("READY", "READY")), "2 models"),
        (StoredRun(models=("READY", "PENDING")), "2 models"),
        (StoredRun(models=("PENDING",)), "PENDING"),
        (StoredRun(files={}), "no files"),
        (StoredRun(files={name: FILES[name] for name in FILES if name != "Z"}), "model file"),
        (StoredRun(files={name: FILES[name] for name in FILES if name != "MLmodel"}), "model file"),
        (StoredRun(files={**FILES, "MLmodel": b"flavors: {}\n"}), "model file"),
        (StoredRun(files={**FILES, "MLmodel": b"flavors: ["}), "model file"),
        (StoredRun(files={**FILES, "MLmodel": b"[]"}), "model file"),
        (StoredRun(files={**FILES, "MLmodel": FILES["MLmodel"].replace(b"Z", b"a")}), "model file"),
        (StoredRun(tags={"mlflow.source.git.commit": None}), "commit"),
        (StoredRun(tags={"mlflow.source.git.commit": "main"}), "commit"),
        (StoredRun(tags={"mlflow.source.git.commit": "d" * 40}), "identity"),
        (StoredRun(tags=dict.fromkeys(f"data.sha256.{name}" for name in CHECKSUMS)), "checksum"),
        (StoredRun(tags={"data.sha256.train.parquet": None}), "identity"),
        (StoredRun(tags={"data.sha256.train.parquet": "d" * 64}), "identity"),
        (StoredRun(tags={"data.sha256.test.parquet": "d" * 64}), "identity"),
        (StoredRun(tags={"data.sha256.train.parquet": "short"}), "checksum"),
        (StoredRun(identity=None), "identity.json"),
        (StoredRun(identity="[]"), "identity"),
        (StoredRun(identity="{"), "identity.json"),
        (StoredRun(params={"cost.review_cost": None}), "cost premises"),
        (StoredRun(params=dict.fromkeys(f"cost.{name}" for name in PREMISES)), "cost premises"),
        (StoredRun(params={"cost.surprise": "1.0"}), "cost premises"),
        (StoredRun(params={"cost.review_cost": "cheap"}), "review_cost"),
        (StoredRun(params={"cost.review_cost": "nan"}), "review_cost"),
        (StoredRun(params={"cost.review_cost": "inf"}), "review_cost"),
        (StoredRun(params={"cost.review_cost": "-1.0"}), "review_cost"),
        (StoredRun(params={"cost.review_cost": "4.0"}), "review_cost"),
        (StoredRun(report=None), "validation_sensitivity.json"),
        (StoredRun(report="{"), "validation_sensitivity.json"),
        (StoredRun(report="[]"), "baseline"),
        (StoredRun(report="{}"), "baseline"),
        (StoredRun(report='["baseline"]'), "baseline"),
        (StoredRun(report=json.dumps([{"scenario": "baseline", **BASELINE}] * 2)), "baseline"),
        (StoredRun(report=json.dumps([{"scenario": "baseline", **PREMISES}])), "review_threshold"),
        (StoredRun(metrics={REVIEW_METRIC: None}), "review_threshold"),
        (StoredRun(metrics={DECLINE_METRIC: None}), "decline_threshold"),
        (StoredRun(baseline={"decline_threshold": None}), "decline_threshold"),
        (StoredRun(metrics={DECLINE_METRIC: 0.31}), "decline_threshold"),
        (StoredRun(baseline={"decline_threshold": math.nan}), "decline_threshold"),
        (StoredRun(baseline={"decline_threshold": "0.3"}), "decline_threshold"),
        # Only null means off. JSON readers turn a number that is too large into infinity.
        (
            StoredRun(baseline={"decline_threshold": math.inf}, metrics={DECLINE_METRIC: math.inf}),
            "decline_threshold",
        ),
        (
            StoredRun(baseline={"decline_threshold": 0.001}, metrics={DECLINE_METRIC: 0.001}),
            "thresholds",
        ),
        (
            StoredRun(baseline={"decline_threshold": 1.5}, metrics={DECLINE_METRIC: 1.5}),
            "thresholds",
        ),
        (
            StoredRun(baseline={"review_threshold": -0.1}, metrics={REVIEW_METRIC: -0.1}),
            "thresholds",
        ),
        (
            StoredRun(baseline={"review_threshold": None}, metrics={REVIEW_METRIC: None}),
            "thresholds",
        ),
    ],
)
def test_run_is_refused_and_no_version_is_created(
    client: MlflowClient, save: Callable[[StoredRun], str], spec: StoredRun, message: str
) -> None:
    run_id = save(spec)
    with pytest.raises(VersionRefusedError, match=message):
        register_model(run_id)
    assert versions_of(client, run_id) == []


def test_limits_of_the_thresholds_are_accepted(save: Callable[[StoredRun], str]) -> None:
    values = {"review_threshold": 0.0, "decline_threshold": 1.0}
    metrics = {f"validation.baseline.{name}": value for name, value in values.items()}
    version = register_model(save(StoredRun(baseline=values, metrics=metrics)))
    assert (version.review_threshold, version.decline_threshold) == (0.0, 1.0)


def test_deleted_run_is_refused(client: MlflowClient, save: Callable[[StoredRun], str]) -> None:
    run_id = save(StoredRun())
    client.delete_run(run_id)
    with pytest.raises(VersionRefusedError, match="deleted"):
        register_model(run_id)
    assert versions_of(client, run_id) == []


def test_unknown_run_and_version_are_refused(save: Callable[[StoredRun], str]) -> None:
    register_model(save(StoredRun()))
    with pytest.raises(VersionRefusedError, match="f" * 32):
        register_model("f" * 32)
    with pytest.raises(VersionRefusedError, match="999"):
        read_version(999)


def change_file(folder: Path) -> None:
    (folder / "Z").write_bytes(b"line\n")


def remove_file(folder: Path) -> None:
    (folder / "a-b").unlink()


def add_file(folder: Path) -> None:
    # MLflow writes a file with this name into its own downloads of a version.
    (folder / "registered_model_meta").write_bytes(b"")


def rename_file(folder: Path) -> None:
    (folder / "a-b").rename(folder / "a-c")


def swap_contents(folder: Path) -> None:
    (folder / "a-b").write_bytes(FILES["a/b"])
    (folder / "a/b").write_bytes(FILES["a-b"])


def move_bytes_between_name_and_content(folder: Path) -> None:
    (folder / "a-b").unlink()
    (folder / "a-b1").write_bytes(b"")


@pytest.mark.parametrize(
    "spoil",
    [
        change_file,
        remove_file,
        add_file,
        rename_file,
        swap_contents,
        move_bytes_between_name_and_content,
    ],
)
def test_changed_files_are_refused(
    client: MlflowClient, save: Callable[[StoredRun], str], spoil: Callable[[Path], None]
) -> None:
    run_id = save(StoredRun())
    version = register_model(run_id)
    spoil(model_folder(client, version))
    with pytest.raises(VersionRefusedError, match="digest"):
        read_version(version.number)
    # Registering again must not cover up the change with a new version.
    with pytest.raises(VersionRefusedError, match="digest"):
        register_model(run_id)
    assert versions_of(client, run_id) == [version.number]


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("model.sha256", None, "digest"),
        ("model.sha256", "d" * 64, "digest"),
        ("run_id", None, "run"),
        ("run_id", "d" * 32, "run"),
        ("git_commit", None, "commit"),
        ("threshold.review", None, "threshold.review"),
        ("threshold.review", "nan", "thresholds"),
        ("threshold.decline", "low", "threshold.decline"),
        ("cost.review_cost", None, "cost premises"),
        ("cost.review_cost", "nan", "review_cost"),
        ("data.sha256.train.parquet", "", "checksum"),
        # Valid values that are not the ones of the run.
        ("git_commit", "d" * 40, "git_commit"),
        ("threshold.review", "0.2", "threshold.review"),
        ("threshold.decline", "inf", r"in \['threshold.decline'\]$"),
        ("cost.review_cost", "4.0", "cost.review_cost"),
        ("data.sha256.train.parquet", "d" * 64, "data.sha256.train.parquet"),
        ("data.sha256.train.parquet", None, "data.sha256.train.parquet"),
        ("data.sha256.test.parquet", "d" * 64, "data.sha256.test.parquet"),
    ],
)
def test_version_with_damaged_tags_is_refused(
    client: MlflowClient,
    save: Callable[[StoredRun], str],
    key: str,
    value: str | None,
    message: str,
) -> None:
    number = register_model(save(StoredRun())).number
    if value is None:
        client.delete_model_version_tag(MODEL_NAME, str(number), key)
    else:
        client.set_model_version_tag(MODEL_NAME, str(number), key, value)
    with pytest.raises(VersionRefusedError, match=message):
        read_version(number)


def test_other_tags_of_a_version_are_allowed(
    client: MlflowClient, save: Callable[[StoredRun], str]
) -> None:
    version = register_model(save(StoredRun()))
    client.set_model_version_tag(MODEL_NAME, str(version.number), "note", "checked")
    assert read_version(version.number) == version


def test_version_of_a_deleted_run_is_refused(
    client: MlflowClient, save: Callable[[StoredRun], str]
) -> None:
    run_id = save(StoredRun())
    number = register_model(run_id).number
    client.delete_run(run_id)
    with pytest.raises(VersionRefusedError, match="deleted"):
        read_version(number)


def test_version_created_by_hand_is_refused(
    client: MlflowClient, save: Callable[[StoredRun], str]
) -> None:
    register_model(save(StoredRun()))
    run_id = save(StoredRun())
    experiment = client.get_run(run_id).info.experiment_id
    found = client.search_logged_models([experiment])
    model = next(model for model in found if model.source_run_id == run_id)
    number = client.create_model_version(MODEL_NAME, model.model_uri, run_id).version
    with pytest.raises(VersionRefusedError):
        read_version(int(number))
    with pytest.raises(VersionRefusedError):
        register_model(run_id)


@pytest.fixture(scope="module")
def splits(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return write_synthetic_splits(tmp_path_factory.mktemp("data") / "splits")


COSTS = CostAssumptions(
    missed_fraud_loss_share=1.0, review_cost=3.0, declined_good_cost=15.0, review_catch_share=0.8
)


@pytest.mark.parametrize(
    ("costs", "declines"),
    [
        (COSTS, True),
        # A free review that finds every fraud leaves nothing to decline.
        (replace(COSTS, review_cost=0.0, review_catch_share=1.0), False),
    ],
)
def test_run_of_the_real_training_can_be_registered(
    splits: Path, monkeypatch: pytest.MonkeyPatch, costs: CostAssumptions, declines: bool
) -> None:
    # The check of the commit has its own tests, and would need this code to be on main.
    monkeypatch.setattr(tracking, "require_reviewed_code", lambda *_: None)
    config = TrainingConfig(
        seed=3,
        calibration_percent=25,
        models={"logistic_regression": {"max_iter": 500}},
        bootstrap=BootstrapSettings(resamples=5, confidence=0.9),
        costs=costs,
        sensitivity={"declined_good_cost": [5.0]},
    )
    data = load_training_data(splits, include_test=False)
    result = train(config, data, {"rows": sum(ROWS.values())}, commit=COMMIT, official=True)
    run_id = result.run_ids[result.selected]
    version = register_model(run_id)

    baseline = result.validation[result.selected].baseline
    assert version.run_id == run_id
    assert version.git_commit == COMMIT
    assert version.data_checksums == data.checksums
    assert version.review_threshold == baseline.review_threshold
    assert version.decline_threshold == baseline.decline_threshold
    assert math.isfinite(version.decline_threshold) is declines
    for premise in fields(CostAssumptions):
        assert getattr(version.cost_premises, premise.name) == getattr(costs, premise.name)


@pytest.fixture
def silent_server() -> Iterator[str]:
    """Healthy, and then never answers anything else."""
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path != "/health":
                release.wait(60)
            self.send_response(200)
            self.end_headers()

        def do_POST(self) -> None:
            self.do_GET()

        def log_message(self, format: str, *arguments: object) -> None: ...

    listener = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    listener.daemon_threads = True
    threading.Thread(target=listener.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{listener.server_port}"
    release.set()
    listener.shutdown()
    listener.server_close()


@pytest.mark.parametrize("call", [lambda: register_model("a" * 32), lambda: read_version(1)])
def test_server_that_stops_answering_is_not_waited_for(
    silent_server: str, monkeypatch: pytest.MonkeyPatch, call: Callable[[], ModelVersion]
) -> None:
    # Only the limits of this project can end the wait, because the variables are not set.
    monkeypatch.setattr(server, "REQUEST_TIMEOUT", "1")
    monkeypatch.setattr(server, "MAX_RETRIES", "0")
    monkeypatch.setenv("MLFLOW_TRACKING_URI", silent_server)
    start = time.monotonic()
    with pytest.raises(MlflowException, match="timeout"):
        call()
    assert time.monotonic() - start < 20


def test_password_of_the_server_is_not_logged(
    silent_server: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Another test may have changed it already.
    logging.getLogger("httpx").setLevel(logging.NOTSET)
    caplog.set_level("INFO")
    server.require_server(silent_server.replace("//", "//someone:private-word@"))
    assert "private-word" not in caplog.text


def test_missing_server_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://127.0.0.1:1")
    with pytest.raises(TrackingUnavailableError, match=r"127\.0\.0\.1:1 "):
        read_version(1)


@pytest.mark.parametrize("module", ["server", "versions", "promotion", "champion"])
def test_usage_statistics_are_off_before_mlflow_loads(module: str) -> None:
    script = f"""
import os, sys

class Watcher:
    def find_spec(self, name, path=None, target=None):
        if name == "mlflow":
            print(os.environ.get("MLFLOW_DISABLE_TELEMETRY"))
            sys.exit()

sys.meta_path.insert(0, Watcher())
import fraud_platform.registry.{module}
"""
    environment = {k: v for k, v in os.environ.items() if k != "MLFLOW_DISABLE_TELEMETRY"}
    result = subprocess.run(
        [sys.executable, "-c", script], env=environment, capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "true"
